"""Guild Finder browsing, recruitment posts and applicants in build 18414."""

import shlex
import struct

from wowcli.gameplay import guild_finder_packets as wire
from wowcli.gameplay.guild import membership
from wowcli.session import emit_data


CRITERIA = {
    "roles": {"tank": 1, "healer": 2, "dps": 4},
    "availability": {"weekdays": 1, "weekends": 2},
    "interests": {"questing": 1, "dungeons": 2, "raids": 4, "pvp": 8, "roleplay": 16},
}
DEFAULT_CRITERIA = {key: sum(values.values()) for key, values in CRITERIA.items()}
LEVELS = {"any": 1, "max": 2}
INVITE_RIGHT = 0x10
USAGE = {
    "guild-find": '[roles=ROLES] [availability=DAYS] [interests=INTERESTS] [name="TEXT"]',
    "guild-recruit-post": "",
    "guild-recruit-post-set": '[listed=yes|no] [roles=ROLES] [availability=DAYS] [interests=INTERESTS] [level=any|max] [comment="TEXT"]',
    "guild-recruits": "",
}
COMMANDS = USAGE.keys()
READERS = {wire.BROWSE_REPLY: wire.decode_browse, wire.POST: wire.decode_post,
           wire.RECRUITS: wire.decode_recruits}


def _options(verb, tokens, allowed):
    result = {}
    for token in tokens:
        field, equals, value = token.partition("=")
        if not equals or field not in allowed or field in result:
            raise ValueError(f"usage: {verb} {USAGE[verb]}".rstrip())
        result[field] = value
    return result


def _mask(value, field, choices):
    if value == "all":
        return sum(choices.values())
    names = value.split(",")
    if len(set(names)) != len(names) or set(names) - choices.keys():
        raise ValueError(f"{field} expects all or a comma-separated selection of {', '.join(choices)}")
    return sum(choices[name] for name in names)


def _criteria(options, previous=None):
    previous = previous or {}
    return {key: (_mask(options[key], key, choices) if key in options else previous.get(key) or DEFAULT_CRITERIA[key])
            for key, choices in CRITERIA.items()}


def _describe(row):
    result = dict(row)
    for field, choices in CRITERIA.items():
        result[field + "_names"] = [name for name, mask in choices.items() if row[field] & mask]
    return result


def _comment(text):
    if len(text) > 255 or any(not char.isprintable() and char not in "\n\t" for char in text):
        raise ValueError("use up to 255 printable characters in a recruitment comment")
    return text.encode("utf-8")


class GuildFinder:
    def __init__(self):
        self.replies = {}

    def receive(self, world, opcode, reader):
        if opcode in READERS:
            self.replies[opcode] = READERS[opcode](reader)
        else:
            if reader.remaining():
                raise ValueError("unexpected guild finder notice payload")
            emit_data(world, "guild_recruits_changed", {})

    def _request(self, world, request, response, payload=b""):
        self.replies.pop(response, None)
        world.send_packet(request, payload)
        world.play._wait(lambda: response in self.replies, 5.0)
        return self.replies.get(response)

    def _browse(self, world, level_field, filters):
        player = world.play.me()
        level = player.u32(level_field) if player else 0
        if level < 1:
            raise ValueError("player level is unavailable")
        body = struct.pack("<IIII", level, filters["availability"], filters["roles"], filters["interests"])
        return self._request(world, wire.BROWSE, wire.BROWSE_REPLY, body)

    def _recruits(self, world, fields):
        guid = membership(world, fields[0])
        if not guid:
            return {"status": "not_in_guild"}
        permissions = world.guild.read_permissions(world, fields)
        if permissions is None:
            return {"status": "permissions_unconfirmed"}
        if permissions["rank_id"] != 0 and not permissions["rights"] & INVITE_RIGHT:
            return {"status": "permission_denied"}
        payload = self._request(world, wire.GET_RECRUITS, wire.RECRUITS, bytes(4))
        if payload is None or membership(world, fields[0]) != guid:
            return {"status": "unconfirmed"}
        return dict(payload, status="confirmed", guild_guid=str(guid))

    def _post(self, world, fields):
        guid = membership(world, fields[0])
        if not guid:
            return {"status": "not_in_guild"}
        payload = self._request(world, wire.GET_POST, wire.POST)
        if membership(world, fields[0]) != guid or wire.POST not in self.replies:
            return {"status": "unconfirmed"}
        if payload is None:
            return {"status": "permission_denied"}
        names = [name for name, mask in LEVELS.items() if payload["level_requirement"] & mask]
        return {"status": "confirmed", "guild_guid": str(guid),
                "post": dict(_describe(payload), level_requirement_names=names)}

    def _set_post(self, world, writer, fields, options):
        before = self._post(world, fields)
        if before["status"] != "confirmed":
            return before
        post = before["post"]
        desired = _criteria(options, post)
        value = options.get("listed")
        if value is not None and value not in {"yes", "no"}:
            raise ValueError("use listed=yes or listed=no")
        if "level" in options and options["level"] not in LEVELS:
            raise ValueError("use level=any or level=max")
        desired.update(listed=post["listed"] if value is None else value == "yes",
                       comment=options.get("comment", post["comment"]),
                       level_requirement=LEVELS[options["level"]] if "level" in options else post["level_requirement"] or 1)
        note = _comment(desired["comment"])
        if all(post[key] == value for key, value in desired.items()):
            return dict(before, status="unchanged")
        body = wire.post_packet(writer, desired["level_requirement"], desired["availability"], desired["roles"],
                                desired["interests"], desired["listed"], note)
        world.send_packet(wire.SET_POST, body)
        observed = self._post(world, fields)
        if (observed["status"] == "confirmed" and observed["guild_guid"] == before["guild_guid"]
                and all(observed["post"][key] == value for key, value in desired.items())):
            return dict(observed, status="updated")
        return dict(observed, status="unconfirmed")

    def _execute(self, world, writer, fields, level_field, verb, args):
        if verb == "guild-find":
            options = _options(verb, args, CRITERIA.keys() | {"name"})
            filters = _criteria(options)
            rows = self._browse(world, level_field, filters)
            name = options.get("name", "").casefold()
            matches = [_describe(row) for row in rows if name in row["name"].casefold()] if rows is not None else None
            return {"status": "confirmed" if rows is not None else "unconfirmed",
                    "criteria": _describe(filters), "guilds": matches}
        if verb == "guild-recruit-post":
            return self._post(world, fields)
        if verb == "guild-recruit-post-set":
            options = _options(verb, args, CRITERIA.keys() | {"listed", "comment", "level"})
            return self._set_post(world, writer, fields, options)
        data = self._recruits(world, fields)
        if data["status"] == "confirmed":
            data["recruits"] = [_describe(row) for row in data["recruits"]]
        return data

    def execute(self, world, writer, fields, level_field, verb, line):
        args = shlex.split(line)[1:]
        if (verb in {"guild-recruit-post", "guild-recruits"} and args
                or verb == "guild-recruit-post-set" and not args):
            raise ValueError(f"usage: {verb} {USAGE[verb]}".rstrip())
        result = self._execute(world, writer, fields, level_field, verb, args)
        emit_data(world, "guild_finder_result", dict(result, command=verb))
