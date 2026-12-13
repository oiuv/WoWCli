"""Player calendar commands with realm-confirmed outcomes."""

import shlex
import struct

from wowcli.gameplay import calendar_packets as wire, holidays
from wowcli.gameplay.guild import membership
from wowcli.session import emit_data


USAGE = {
    "calendar-list": "",
    "calendar-holidays": "[ID|TEXT] [limit=N]",
    "calendar-pending": "",
    "calendar-event": "EVENT_ID",
    "calendar-create": '"TITLE" at=YYYY-MM-DDTHH:MM [type=TYPE] [description="TEXT"] [dungeon=ID] [scope=personal|guild]',
    "calendar-edit": 'EVENT_ID [title="TITLE"] [at=YYYY-MM-DDTHH:MM] [type=TYPE] [description="TEXT"] [dungeon=ID]',
    "calendar-invite": "EVENT_ID PLAYER",
    "calendar-rsvp": "EVENT_ID accept|tentative|decline",
    "calendar-signup": "EVENT_ID [tentative]",
    "calendar-uninvite": "EVENT_ID INVITE_ID",
    "calendar-cancel": "EVENT_ID confirm=1",
}
COMMANDS = USAGE.keys()
_EVENT_FIELDS = ("title", "description", "at", "type", "dungeon")
_RSVP = {"accept": "accepted", "tentative": "tentative", "decline": "declined"}
_GUILD_EVENT = 0x400
_CREATE_GUILD_EVENT = 0x00100000
_LOCKED = 0x10
_READERS = {
    wire.CALENDAR: wire.decode_calendar,
    wire.EVENT: wire.decode_event,
    wire.INVITE_RESULT: wire.decode_invite_result,
    wire.PENDING: lambda reader: {"pending": reader.read_u32()},
    wire.ERROR: wire.decode_error,
}
_ALERTS = {
    wire.INVITE_ALERT: ("calendar_invitation", wire.decode_invite_alert),
    wire.UPDATE_ALERT: ("calendar_event_updated", wire.decode_update_alert),
    wire.REMOVE_ALERT: ("calendar_event_removed", wire.decode_remove_alert),
    wire.UNINVITE_ALERT: ("calendar_invitation_removed", wire.decode_uninvite_alert),
}
_ERRORS = {
    5: "permission_denied", 6: "event_not_found", 7: "not_invited", 9: "not_in_guild",
    10: "already_invited", 11: "player_not_found", 12: "different_faction",
    13: "ignored", 14: "invite_limit", 16: "invalid_date", 17: "invalid_time",
    19: "title_required", 20: "event_passed", 21: "event_locked",
    22: "cannot_remove_organizer", 24: "calendar_disabled", 29: "not_invited",
    38: "guild_invite_unavailable",
}


class CalendarOutcome(Exception):
    def __init__(self, status, **fields):
        super().__init__(status)
        self.result = dict(fields, status=status)


def _id(value):
    if not value.isascii() or not value.isdecimal() or len(value) > 20:
        raise ValueError("Use the numeric ID reported by the calendar.")
    number = int(value)
    if not 0 < number < 1 << 64:
        raise ValueError("The calendar ID is out of range.")
    return str(number)


def _text(value, label, limit, required=False):
    if not all(char.isprintable() for char in value) or (required and not value.strip()):
        raise ValueError(f"{label} must contain printable text.")
    if len(value.encode()) > limit:
        raise ValueError(f"{label} supports up to {limit} UTF-8 bytes.")
    return value


def _options(args, available):
    options = {}
    for arg in args:
        key, separator, value = arg.partition("=")
        if not separator or key not in available or key in options:
            raise ValueError(f"Unexpected calendar option {arg!r}.")
        options[key] = value
    if "title" in options:
        _text(options["title"], "Title", 255, required=True)
    if "description" in options:
        _text(options["description"], "Description", 2047)
    if "at" in options:
        wire.encode_time(options["at"])
    if "type" in options and options["type"] not in wire.TYPES:
        raise ValueError("Choose a type from " + ", ".join(wire.TYPES) + ".")
    if "dungeon" in options:
        dungeon = int(options["dungeon"])
        if not -1 <= dungeon <= 0x7FFFFFFF:
            raise ValueError("Use a valid dungeon ID or -1 to clear it.")
        options["dungeon"] = dungeon
    return options


def _matches(event, expected):
    return all(event[key] == expected[key] for key in _EVENT_FIELDS)


def _visible_calendar(data, own_guid, guild_guid):
    own_invitations = {row["event_id"] for row in data["invitations"]}
    events = [
        row for row in data["events"]
        if row["creator_guid"] == own_guid or row["event_id"] in own_invitations
        or (guild_guid != "0" and row["guild_guid"] == guild_guid)
    ]
    events.sort(key=lambda row: (row["at"] or "", int(row["event_id"])))
    visible_ids = {row["event_id"] for row in events}
    return dict(
        data, events=events, invitations=[row for row in data["invitations"] if row["event_id"] in visible_ids],
    )


class Calendar:
    def __init__(self):
        self.replies = {}

    def receive(self, world, opcode, reader):
        if opcode in _READERS:
            payload = _READERS[opcode](reader)
            if reader.remaining():
                raise ValueError("Unexpected calendar reply data.")
            self.replies[opcode] = payload
        else:
            event, decode = _ALERTS[opcode]
            payload = decode(reader)
            if opcode == wire.INVITE_ALERT:
                if payload["creator_guid"] == str(world.char_guid):
                    return
                if payload["flags"] & _GUILD_EVENT and payload["rank"] == 2:
                    event = "calendar_guild_event_published"
                    payload = {key: value for key, value in payload.items() if key != "invite_id"}
            emit_data(world, event, payload)

    def _server_error(self):
        result = self.replies.pop(wire.ERROR, None)
        if result is not None:
            status = _ERRORS.get(result["error_code"], "server_rejected")
            raise CalendarOutcome(status, **result)

    def _wait_reply(self, world, opcode, matches, *, mutation=False):
        def ready():
            reply = self.replies.get(opcode)
            return wire.ERROR in self.replies or (reply is not None and matches(reply))

        world.play._wait(ready, 5.0)
        self._server_error()
        reply = self.replies.pop(opcode, None)
        if reply is None or not matches(reply):
            raise CalendarOutcome("unconfirmed" if mutation else "timed_out")
        return reply

    def _request(self, world, opcode, response, payload=b"", matches=lambda row: True, *, mutation=False):
        self.replies.pop(response, None)
        world.send_packet(opcode, payload)
        return self._wait_reply(world, response, matches, mutation=mutation)

    def _list(self, world, guild_field, *, mutation=False):
        data = self._request(world, wire.GET_CALENDAR, wire.CALENDAR, mutation=mutation)
        return _visible_calendar(data, str(world.char_guid), str(membership(world, guild_field)))

    def _detail(self, world, listed, *, mutation=False):
        event_id = listed["event_id"]
        payload = struct.pack("<Q", int(event_id))
        event = self._request(
            world, wire.GET_EVENT, wire.EVENT, payload,
            lambda row: row["event_id"] == event_id and row["send_type"] == 0, mutation=mutation,
        )
        if event["creator_guid"] != listed["creator_guid"] or event["guild_guid"] != listed["guild_guid"]:
            raise CalendarOutcome("event_changed", event_id=event_id)
        return event

    def _choose_event(self, world, guild_field, event_id, *, organizer=False):
        snapshot = self._list(world, guild_field)
        listed = next((row for row in snapshot["events"] if row["event_id"] == event_id), None)
        if listed is None:
            raise CalendarOutcome("event_not_visible", event_id=event_id)
        own = str(world.char_guid)
        if organizer and listed["creator_guid"] != own:
            raise CalendarOutcome("organizer_required", event_id=event_id)
        event = self._detail(world, listed)
        own_ids = {row["invite_id"] for row in event["invites"] if row["invitee_guid"] == own}
        own_invite = next((
            row for row in snapshot["invitations"]
            if row["event_id"] == event_id and row["invite_id"] in own_ids
        ), None)
        own_guild = str(membership(world, guild_field))
        if event["creator_guid"] != own and own_invite is None and (
            own_guild == "0" or event["guild_guid"] != own_guild
        ):
            raise CalendarOutcome("event_not_visible", event_id=event_id)
        return event, own_invite, snapshot.get("realm_time")

    def _with_names(self, world, event):
        names = world.social.names
        own = world.char_guid
        guids = {int(row["invitee_guid"]) for row in event["invites"]} | {int(event["creator_guid"])}
        unknown = guids - names.keys() - {0, own}
        for guid in sorted(unknown):
            world.query_player_name(guid)
        if unknown:
            world.play._wait(lambda: unknown <= names.keys(), 2.0)
        known = dict(names)
        known[own] = world.char_name
        return dict(
            event, organizer=known.get(int(event["creator_guid"])),
            invites=[dict(row, player=known.get(int(row["invitee_guid"]))) for row in event["invites"]],
        )

    def _create(self, world, writer, guild_fields, args):
        title = _text(args[0], "Title", 255, required=True)
        options = _options(args[1:], {"at", "type", "description", "dungeon", "scope"})
        scope = options.pop("scope", "personal")
        if scope not in {"personal", "guild"}:
            raise ValueError("Choose scope=personal or scope=guild.")
        if "at" not in options:
            raise ValueError("Enter the event time with at=YYYY-MM-DDTHH:MM.")
        expected = {"type": "other", "description": "", "dungeon": -1, "title": title, **options}
        guild_field = guild_fields[0]
        snapshot = self._list(world, guild_field)
        if snapshot["realm_time"] and expected["at"] < snapshot["realm_time"]:
            raise CalendarOutcome("event_passed", realm_time=snapshot["realm_time"])
        guild_guid = 0
        flags = 0
        if scope == "guild":
            guild_guid = membership(world, guild_field)
            if not guild_guid:
                raise CalendarOutcome("not_in_guild")
            permissions = world.guild.read_permissions(world, guild_fields)
            if permissions is None or membership(world, guild_field) != guild_guid:
                raise CalendarOutcome("permissions_unconfirmed")
            if not permissions["rights"] & _CREATE_GUILD_EVENT:
                raise CalendarOutcome("permission_denied")
            flags = _GUILD_EVENT
        body = wire.encode_add(writer, world.char_guid, expected, flags)
        result = self._request(
            world, wire.ADD_EVENT, wire.EVENT, body,
            lambda row: row["send_type"] == 1 and row["creator_guid"] == str(world.char_guid)
            and row["guild_guid"] == str(guild_guid) and row["flags"] == flags
            and _matches(row, expected), mutation=True,
        )
        return {"status": "created", "event": self._with_names(world, result)}

    def _edit(self, world, writer, event, own_invite_id, args):
        if not args:
            raise ValueError("Provide at least one event field to edit.")
        expected = dict(event, **_options(args, _EVENT_FIELDS))
        if _matches(event, expected):
            return {"status": "unchanged", "event": self._with_names(world, event)}
        payload = wire.encode_edit(writer, event["event_id"], own_invite_id, expected)
        world.send_packet(wire.UPDATE_EVENT, payload)
        confirmed = self._detail(world, event, mutation=True)
        if not _matches(confirmed, expected):
            raise CalendarOutcome("unconfirmed")
        return {"status": "updated", "event": self._with_names(world, confirmed)}

    def _invite(self, world, writer, event, own_invite_id, name):
        _text(name, "Player name", 511, required=True)
        if any(char.isspace() for char in name):
            raise ValueError("Enter one character name without spaces.")
        if name.casefold() == world.char_name.casefold():
            raise CalendarOutcome("already_invited", player=name)
        current = self._with_names(world, event)
        for invite in current["invites"]:
            if invite["player"] is None and invite["invitee_guid"] != "0":
                raise CalendarOutcome("attendee_name_unavailable", invite_id=invite["invite_id"])
            if (invite["player"] or "").casefold() == name.casefold():
                raise CalendarOutcome("already_invited", invite=invite)
        event_id = event["event_id"]
        previous_ids = {invite["invite_id"] for invite in event["invites"]}
        body = wire.encode_invite(writer, event_id, own_invite_id, name, bool(event["flags"] & _GUILD_EVENT))
        ack = self._request(
            world, wire.INVITE, wire.INVITE_RESULT, body,
            lambda row: row["event_id"] == event_id and row["invite_id"] not in previous_ids,
            mutation=True,
        )
        confirmed = self._with_names(world, self._detail(world, event, mutation=True))
        invite = next((row for row in confirmed["invites"] if row["invite_id"] == ack["invite_id"]), None)
        if invite is None or invite["invitee_guid"] != ack["invitee_guid"]:
            raise CalendarOutcome("unconfirmed")
        if invite["player"] and invite["player"].casefold() != name.casefold():
            raise CalendarOutcome("unconfirmed", invite=invite)
        return {"status": "invited", "invite": dict(invite, player=invite["player"] or name)}

    def _rsvp(self, world, event, own_invite, answer):
        if answer not in _RSVP:
            raise ValueError("Choose accept, tentative, or decline.")
        if own_invite is None:
            raise CalendarOutcome("not_invited")
        status = _RSVP[answer]
        if own_invite["invite_status"] == status:
            return {"status": "unchanged", "invite_status": status, "invite_id": own_invite["invite_id"]}
        if event["flags"] & _LOCKED:
            raise CalendarOutcome("event_locked")
        invite_id = own_invite["invite_id"]
        payload = struct.pack("<QQB", int(event["event_id"]), int(invite_id), wire.STATUSES.index(status))
        world.send_packet(wire.RSVP, payload)
        confirmed = self._detail(world, event, mutation=True)
        invite = next((
            row for row in confirmed["invites"]
            if row["invite_id"] == invite_id and row["invitee_guid"] == str(world.char_guid)
        ), None)
        if invite is None or invite["invite_status"] != status:
            raise CalendarOutcome("unconfirmed")
        return {"status": "responded", "invite": invite}

    def _signup(self, world, writer, guild_field, event, own_invite, realm_time, tentative):
        guild_guid = membership(world, guild_field)
        if not event["flags"] & _GUILD_EVENT or not guild_guid or event["guild_guid"] != str(guild_guid):
            raise CalendarOutcome("guild_event_required")
        status = "tentative" if tentative else "signed_up"
        if own_invite is not None:
            old_status = own_invite["invite_status"]
            outcome = "unchanged" if status == old_status else "already_participating"
            return {"status": outcome, "invite_status": old_status, "invite_id": own_invite["invite_id"]}
        if event["flags"] & _LOCKED:
            raise CalendarOutcome("event_locked")
        if event["at"] and realm_time and event["at"] < realm_time:
            raise CalendarOutcome("event_passed", realm_time=realm_time)
        own = str(world.char_guid)
        if any(row["invitee_guid"] == own for row in event["invites"]):
            raise CalendarOutcome("already_participating")
        world.send_packet(wire.SIGNUP, wire.encode_signup(writer, event["event_id"], tentative))
        confirmed = self._detail(world, event, mutation=True)
        invite = next((
            row for row in confirmed["invites"]
            if row["invitee_guid"] == own and row["invite_status"] == status
        ), None)
        if invite is None:
            raise CalendarOutcome("unconfirmed")
        return {"status": "signed_up", "invite": invite}

    def _uninvite(self, world, writer, event, own_invite_id, invite_id):
        invite = next((row for row in event["invites"] if row["invite_id"] == invite_id), None)
        if invite is None:
            raise CalendarOutcome("not_invited", invite_id=invite_id)
        if invite["invitee_guid"] == event["creator_guid"]:
            raise CalendarOutcome("cannot_remove_organizer", invite_id=invite_id)
        world.send_packet(wire.REMOVE_INVITE, wire.encode_uninvite(writer, event["event_id"], own_invite_id, invite))
        confirmed = self._detail(world, event, mutation=True)
        if any(row["invite_id"] == invite_id for row in confirmed["invites"]):
            raise CalendarOutcome("unconfirmed", invite_id=invite_id)
        return {"status": "invitation_removed", "invite_id": invite_id}

    def _cancel(self, world, guild_field, event, own_invite_id):
        event_id = event["event_id"]
        payload = struct.pack("<QQI", int(own_invite_id), int(event_id), event["flags"])
        world.send_packet(wire.REMOVE_EVENT, payload)
        snapshot = self._list(world, guild_field, mutation=True)
        if any(row["event_id"] == event_id for row in snapshot["events"]):
            raise CalendarOutcome("unconfirmed")
        return {"status": "canceled"}

    def _event_command(self, world, writer, guild_field, verb, event_id, args):
        if verb == "calendar-cancel" and args != ["confirm=1"]:
            raise ValueError("Use calendar-cancel EVENT_ID confirm=1.")
        if verb == "calendar-signup" and args not in ([], ["tentative"]):
            raise ValueError("Use calendar-signup EVENT_ID [tentative].")
        organizer = verb not in {"calendar-event", "calendar-rsvp", "calendar-signup"}
        event, own_invite, realm_time = self._choose_event(world, guild_field, event_id, organizer=organizer)
        own_invite_id = own_invite["invite_id"] if own_invite else "0"
        if verb == "calendar-event":
            return {"status": "ok", "event": self._with_names(world, event)}
        if verb == "calendar-edit":
            return self._edit(world, writer, event, own_invite_id, args)
        if verb == "calendar-invite":
            return self._invite(world, writer, event, own_invite_id, args[0])
        if verb == "calendar-rsvp":
            return self._rsvp(world, event, own_invite, args[0])
        if verb == "calendar-signup":
            return self._signup(world, writer, guild_field, event, own_invite, realm_time, bool(args))
        if verb == "calendar-uninvite":
            return self._uninvite(world, writer, event, own_invite_id, _id(args[0]))
        return self._cancel(world, guild_field, event, own_invite_id)

    def execute(self, world, writer, guild_fields, verb, line):
        args = shlex.split(line)[1:]
        required = {
            "calendar-list": 0, "calendar-pending": 0, "calendar-event": 1,
            "calendar-invite": 2, "calendar-rsvp": 2, "calendar-uninvite": 2, "calendar-cancel": 2,
        }
        if verb in required:
            valid = len(args) == required[verb]
        elif verb == "calendar-holidays":
            valid = len(args) <= 2
        elif verb == "calendar-signup":
            valid = len(args) in (1, 2)
        else:
            valid = len(args) >= 2
        if not valid:
            raise ValueError(f"Usage: {verb} {USAGE[verb]}".rstrip())
        self.replies.pop(wire.ERROR, None)
        event_id = None
        try:
            if verb == "calendar-list":
                result = dict(self._list(world, guild_fields[0]), status="ok")
                result["holidays"] = [{"holiday_id": row["holiday_id"], "texture": row["texture"]}
                                       for row in result["holidays"]]
            elif verb == "calendar-holidays":
                query, limit = holidays.parse(args)
                data = self._request(world, wire.GET_CALENDAR, wire.CALENDAR)
                result = holidays.search(world.client_catalog, data, query, limit)
            elif verb == "calendar-pending":
                result = dict(self._request(world, wire.GET_PENDING, wire.PENDING), status="ok")
            elif verb == "calendar-create":
                result = self._create(world, writer, guild_fields, args)
            else:
                event_id = _id(args[0])
                result = self._event_command(world, writer, guild_fields[0], verb, event_id, args[1:])
        except CalendarOutcome as outcome:
            result = outcome.result
        if event_id is not None:
            result.setdefault("event_id", event_id)
        emit_data(world, "calendar_result", dict(result, command=verb))
