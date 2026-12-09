"""Manage guild rank definitions and disband a guild through the world session."""

import shlex
import struct

from wowcli.gameplay.guild import membership
from wowcli.gameplay.guild_members import ERRORS
from wowcli.session import emit_data


QUERY, RANKS = 0x0D50, 0x0A79
ADD, EDIT, DELETE, MOVE, DISBAND = 0x047A, 0x0C7A, 0x0D79, 0x0CD1, 0x0D73
DISBANDED = 0x1E68
CHANGE_RANK_RESULT = 16
REPLIES = {RANKS, DISBANDED}
MIN_RANKS, MAX_RANKS, BANK_TABS = 2, 10, 8
MAX_DAILY_GOLD = 0x7FFFFFFF // 10000  # The realm multiplies the signed gold allowance by GOLD.
BASE_RIGHT = 0x40
GUILD_RIGHTS = {
    "chat_listen": 0x1, "chat_speak": 0x2, "officer_listen": 0x4, "officer_speak": 0x8,
    "invite": 0x10, "remove": 0x20, "promote": 0x80, "demote": 0x100, "edit_motd": 0x1000,
    "edit_public_note": 0x2000, "view_officer_note": 0x4000, "edit_officer_note": 0x8000,
    "edit_info": 0x10000, "lock_gold": 0x20000, "repair": 0x40000, "withdraw_gold": 0x80000,
    "create_event": 0x100000, "require_authenticator": 0x200000, "modify_bank_tab": 0x400000,
}
TAB_RIGHTS = {"view": 0x1, "deposit": 0x2, "edit_text": 0x4}
USAGE = {
    "guild-ranks": "[RANK_ID]",
    "guild-rank-add": '"NAME"',
    "guild-rank-edit": 'RANK_ID [name="NAME"] [rights=RIGHT[,RIGHT]|none] [gold=GOLD] [tab=N:RIGHTS:SLOTS]...',
    "guild-rank-delete": "RANK_ID confirm=1",
    "guild-rank-move": "RANK_ID up|down",
    "guild-disband": "confirm=1",
}
COMMANDS = USAGE.keys()


def decode_ranks(reader):
    count = reader.read_bits(17)
    if not MIN_RANKS <= count <= MAX_RANKS:
        raise ValueError("invalid guild rank count")
    lengths = [reader.read_bits(7) for _ in range(count)]
    rows = []
    for length in lengths:
        rank_id, gold = reader.read_u32(), reader.read_u32()
        tabs = [{"tab": tab + 1, "daily_withdrawals": reader.read_u32(), "rights": reader.read_u32()}
                for tab in range(BANK_TABS)]
        name = reader.read_string(length).decode("utf-8", errors="replace")
        order, rights = reader.read_u32(), reader.read_u32()
        rows.append({"id": rank_id, "order": order, "name": name, "rights": rights,
                     "daily_gold": gold, "tabs": tabs})
    if (reader.remaining() or len({row["id"] for row in rows}) != count
            or {row["order"] for row in rows} != set(range(count))):
        raise ValueError("invalid guild rank list")
    return sorted(rows, key=lambda row: row["order"])


def _encode_name(writer, name):
    encoded = name.encode("utf-8")
    if not 1 <= len(encoded) <= 15 or not name.isprintable() or name != name.strip() or "|" in name:
        raise ValueError("use a printable rank name of up to 15 UTF-8 bytes")
    bits = writer()
    bits.bits(len(encoded), 7)
    return bits.flush() + encoded


def rank_edit_packet(writer, before, after):
    tabs = [value for tab in after["tabs"] for value in (tab["rights"], tab["daily_withdrawals"])]
    return (struct.pack("<21I", 1, *tabs, after["daily_gold"], before["rights"], after["rights"], before["order"])
            + _encode_name(writer, after["name"]))


def _flags(text, choices):
    names = text.split(",")
    if text == "none":
        return 0
    if (invalid := set(names) - choices.keys()):
        raise ValueError(f"invalid permission {sorted(invalid)[0]!r}; choices: {', '.join(choices)} or none")
    if len(set(names)) != len(names):
        raise ValueError("list each permission once")
    return sum(choices[name] for name in names)


def _number(value, lower, upper, name):
    if not value.isdecimal() or not lower <= int(value) <= upper:
        raise ValueError(f"{name} must be between {lower} and {upper}")
    return int(value)


def _describe(row):
    return dict(row, permissions=[name for name, flag in GUILD_RIGHTS.items() if row["rights"] & flag],
                tabs=[dict(tab, permissions=[name for name, flag in TAB_RIGHTS.items() if tab["rights"] & flag])
                      for tab in row["tabs"]])


def apply_changes(before, options, purchased_tabs):
    result = dict(before, tabs=[dict(row) for row in before["tabs"]])
    seen = set()
    for option in options:
        key, equals, value = option.partition("=")
        if not equals or key not in {"name", "rights", "gold", "tab"}:
            raise ValueError(f"usage: guild-rank-edit {USAGE['guild-rank-edit']}")
        if key == "tab":
            spec = value.split(":")
            if len(spec) != 3:
                raise ValueError("use tab=N:RIGHTS:SLOTS, for example tab=1:view,deposit:5")
            tab = _number(spec[0], 1, BANK_TABS, "tab")
            if tab > purchased_tabs:
                raise ValueError("select a purchased bank tab")
            key = ("tab", tab)
            result["tabs"][tab - 1].update(rights=_flags(spec[1], TAB_RIGHTS),
                                          daily_withdrawals=_number(spec[2], 0, 0x7FFFFFFF, "daily withdrawals"))
        elif key == "name":
            result["name"] = value
        elif key == "rights":
            original = before["rights"] & ~sum(GUILD_RIGHTS.values())
            result["rights"] = original | BASE_RIGHT | _flags(value, GUILD_RIGHTS)
        else:
            result["daily_gold"] = _number(value, 0, MAX_DAILY_GOLD, "daily gold")
        if key in seen:
            raise ValueError("each setting and bank tab can be supplied once")
        seen.add(key)
    return result


class GuildAdmin:
    def __init__(self):
        self.ranks = None
        self.disbanded = False

    def receive(self, world, opcode, reader):
        if opcode == RANKS:
            self.ranks = decode_ranks(reader)
        elif reader.remaining():
            raise ValueError("unexpected guild disband notice trailer")
        else:
            self.disbanded = True
            emit_data(world, "guild_disband_notice", {})

    def _read(self, world, pack, fields, guild_guid):
        if membership(world, fields[0]) != guild_guid:
            return None
        self.ranks = None
        world.send_packet(QUERY, pack(guild_guid, (0, 2, 5, 4, 3, 7, 6, 1), (6, 0, 1, 7, 3, 2, 5, 4)))
        world.play._wait(lambda: self.ranks is not None or membership(world, fields[0]) != guild_guid, 5.0)
        return self.ranks if membership(world, fields[0]) == guild_guid else None

    def _disband(self, world, fields, guild_guid):
        self.disbanded = False
        world.send_packet(DISBAND)
        world.play._wait(lambda: self.disbanded and not membership(world, fields[0]), 6.0)
        status = "disbanded" if self.disbanded and not membership(world, fields[0]) else "unconfirmed"
        return {"status": status, "guild_guid": str(guild_guid)}

    def _submit(self, world, pack, fields, guid, opcode, payload):
        actor = world.play.me()
        if not actor or membership(world, fields[0]) != guid or actor.u32(fields[1]) != 0:
            return None, {"status": "permission_denied"}
        world.guild_members.results.pop(CHANGE_RANK_RESULT, None)
        world.send_packet(opcode, payload)
        ranks = self._read(world, pack, fields, guid)
        error = world.guild_members.results.get(CHANGE_RANK_RESULT)
        status = dict(error, status="rejected", reason=ERRORS.get(error["result_code"], "unknown")) \
            if error and error["result_code"] else None
        return ranks, status

    def _add(self, world, writer, pack, fields, guid, ranks, name):
        if len(ranks) >= MAX_RANKS:
            return {"status": "rank_limit"}
        payload = struct.pack("<I", len(ranks)) + _encode_name(writer, name)
        after, error = self._submit(world, pack, fields, guid, ADD, payload)
        if error:
            return error
        existing = {row["id"] for row in ranks}
        created = [row for row in after or () if row["id"] not in existing and row["name"] == name]
        if len(created) == 1:
            return {"status": "added", "rank": _describe(created[0])}
        return {"status": "unconfirmed"}

    def _edit(self, world, writer, pack, fields, guid, rank, options):
        if not rank["id"] and any(not option.startswith("name=") for option in options):
            return {"status": "leader_permissions_fixed"}
        purchased_tabs = 0
        if any(option.startswith("tab=") for option in options):
            permissions = world.guild.read_permissions(world, fields)
            if permissions is None:
                return {"status": "permissions_unconfirmed"}
            purchased_tabs = permissions["purchased_tabs"]
        expected = apply_changes(rank, options, purchased_tabs)
        if expected == rank:
            return {"status": "unchanged", "rank": _describe(rank)}
        payload = rank_edit_packet(writer, rank, expected)
        after, error = self._submit(world, pack, fields, guid, EDIT, payload)
        if error:
            return error
        current = next((row for row in after or () if row["id"] == rank["id"]), None)
        return {"status": "updated" if current == expected else "unconfirmed",
                "rank": _describe(current) if current else None}

    def _restructure(self, world, writer, pack, fields, guid, ranks, rank, verb, arg):
        if rank["id"] == 0:
            return {"status": "leader_rank_fixed"}
        if verb == "guild-rank-delete":
            if len(ranks) <= MIN_RANKS:
                return {"status": "minimum_ranks"}
            roster = world.guild.read(world, writer, fields)
            if (roster.get("guild") or {}).get("guid") != str(guid) or roster.get("members") is None:
                return {"status": "roster_unconfirmed"}
            count = sum(row["rank_id"] == rank["id"] for row in roster["members"])
            if count:
                return {"status": "rank_in_use", "member_count": count}
        # The realm rewrites guild_rank rows on move/delete. Its INSERT omits the stored gold limit.
        affected = [row["id"] for row in ranks if row["id"] and row["daily_gold"]
                    and (verb != "guild-rank-delete" or row["id"] != rank["id"])]
        if affected:
            return {"status": "quota_persistence_unavailable", "ranks_with_gold_limits": affected}

        order = [row["id"] for row in ranks]
        index = rank["order"]
        payload = struct.pack("<I", index)
        if verb == "guild-rank-delete":
            order.pop(index)
            opcode, success = DELETE, "deleted"
        else:
            destination = index - 1 if arg == "up" else index + 1
            if not 1 <= destination < len(ranks):
                return {"status": "no_rank_in_direction"}
            order[index], order[destination] = order[destination], order[index]
            opcode, payload, success = MOVE, payload + bytes([0x80 if arg == "up" else 0]), "moved"
        after, error = self._submit(world, pack, fields, guid, opcode, payload)
        if error:
            return error
        observed = [row["id"] for row in after] if after is not None else None
        return {"status": success if observed == order else "unconfirmed", "order": observed}

    def _execute(self, world, writer, pack, fields, verb, args):
        guild_guid = membership(world, fields[0])
        if not guild_guid:
            return {"status": "not_in_guild"}
        if verb != "guild-ranks" and world.play.me().u32(fields[1]) != 0:
            return {"status": "permission_denied"}
        if verb == "guild-disband":
            return self._disband(world, fields, guild_guid)
        ranks = self._read(world, pack, fields, guild_guid)
        if ranks is None:
            return {"status": "unconfirmed"}
        if verb == "guild-rank-add":
            return self._add(world, writer, pack, fields, guild_guid, ranks, args[0])
        if verb == "guild-ranks" and not args:
            return {"status": "confirmed", "ranks": [_describe(row) for row in ranks]}
        rank_id = _number(args[0], 0, 254, "rank ID")
        rank = next((row for row in ranks if row["id"] == rank_id), None)
        if rank is None:
            return {"status": "rank_not_found", "rank_id": rank_id}
        if verb == "guild-ranks":
            return {"status": "confirmed", "ranks": [_describe(rank)]}
        if verb == "guild-rank-edit":
            result = self._edit(world, writer, pack, fields, guild_guid, rank, args[1:])
        else:
            result = self._restructure(world, writer, pack, fields, guild_guid, ranks, rank, verb, args[1])
        return dict(result, rank_id=rank_id)

    def execute(self, world, writer, pack, fields, verb, line):
        args = shlex.split(line)[1:]
        valid = {"guild-ranks": len(args) <= 1, "guild-rank-add": len(args) == 1, "guild-rank-edit": len(args) >= 2,
                 "guild-rank-delete": len(args) == 2 and args[1] == "confirm=1",
                 "guild-rank-move": len(args) == 2 and args[1] in {"up", "down"},
                 "guild-disband": args == ["confirm=1"]}
        if not valid[verb]:
            raise ValueError(f"usage: {verb} {USAGE[verb]}")
        result = self._execute(world, writer, pack, fields, verb, args)
        emit_data(world, "guild_admin_result", dict(result, command=verb))
