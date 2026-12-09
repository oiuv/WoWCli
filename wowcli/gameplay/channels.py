"""Observe channel membership and chat from the build 18414 realm."""

from collections import deque
import struct

from wowcli.session import emit_data


LEAVE, REQUEST_MEMBERS, MEMBERS, NOTICE = 0x042A, 0x0C1B, 0x0B22, 0x0F06
CHANNEL_CHAT = 17
COMMANDS = {"channels", "join-channel", "leave-channel", "channel-members", "channel-say", "channel-history"}
JOINED, LEFT, NOT_MEMBER, KICKED, PLAYER_BANNED, ALREADY_MEMBER = 2, 3, 5, 0x12, 0x14, 0x17
NOTICE_STATUS = {
    0: "member_joined", 1: "member_left", JOINED: "joined", LEFT: "left", 4: "wrong_password",
    NOT_MEMBER: "not_joined", 0x11: "muted", KICKED: "member_kicked", 0x13: "banned",
    PLAYER_BANNED: "member_banned", ALREADY_MEMBER: "already_joined", 0x1A: "wrong_faction",
    0x1B: "invalid_name", 0x1F: "throttled", 0x20: "wrong_area", 0x21: "not_in_lfg",
}
JOIN_REPLIES = {JOINED, 4, 0x13, ALREADY_MEMBER, 0x1A, 0x1B, 0x20, 0x21}
SAY_FAILURES = {NOT_MEMBER, 0x11, 0x1F, 0x20}


def decode_notice(reader):
    code = reader.read_u8()
    name = reader.read_cstr().decode("utf-8", errors="replace")
    result = {"channel": name, "code": code, "status": NOTICE_STATUS.get(code, "notice")}
    if code == JOINED:
        result["flags"], result["channel_id"] = reader.read_u8(), reader.read_u32()
        reader.read_u32()
    elif code == LEFT:
        result["channel_id"] = reader.read_u32()
        reader.read_u8()  # Constant channel flag.
    elif code in (0, 1, KICKED, PLAYER_BANNED, ALREADY_MEMBER):
        result["member_guid"] = str(reader.read_u64())
        if code in (KICKED, PLAYER_BANNED):
            result["moderator_guid"] = str(reader.read_u64())
    return result


def decode_members(reader):
    reader.read_u8()  # Channel list type.
    name = reader.read_cstr().decode("utf-8", errors="replace")
    flags, count = reader.read_u8(), reader.read_u32()
    if reader.remaining() != count * 13:
        raise ValueError("invalid channel member list length")
    members = [(reader.read_u64(), reader.read_u32(), reader.read_u8()) for _ in range(count)]
    return name, flags, members


def _name_and_rest(line):
    if not line:
        return "", ""
    if line.startswith('"'):
        name, closing, tail = line[1:].partition('"')
        if not closing or (tail and not tail[0].isspace()):
            raise ValueError("expected a double-quoted channel name followed by a space")
        return name, tail.lstrip()
    parts = line.split(maxsplit=1)
    return parts[0], parts[1] if len(parts) > 1 else ""


def _utf8(value, label, limit):
    encoded = value.encode("utf-8")
    if not encoded or len(encoded) > limit or any(char in value for char in "\x00\r\n"):
        raise ValueError(f"{label} requires 1 to {limit} UTF-8 bytes and no NUL or newline")
    return encoded


class ChatChannels:
    def __init__(self):
        self.joined = {}
        self.notices = deque(maxlen=50)
        self.messages = deque(maxlen=100)
        self.last_members = None
        self.sequence = 0

    def receive_notice(self, world, reader):
        result = decode_notice(reader)
        code, name = result["code"], result["channel"]
        key = name.casefold()
        if code == JOINED:
            channel_id = result["channel_id"]
            if channel_id:
                for previous, row in list(self.joined.items()):
                    if row["channel_id"] == channel_id:
                        del self.joined[previous]
            self.joined[key] = {"channel": name, "channel_id": channel_id, "flags": result["flags"]}
        elif code == ALREADY_MEMBER and result["member_guid"] == str(world.char_guid):
            self.joined.setdefault(key, {"channel": name, "channel_id": 0, "flags": None})
        elif code in (LEFT, NOT_MEMBER) or (code in (KICKED, PLAYER_BANNED)
                                            and result["member_guid"] == str(world.char_guid)):
            self.joined.pop(key, None)
        self.sequence += 1
        self.notices.append((self.sequence, result))
        emit_data(world, "channel_notice", result)
        return result

    def receive_members(self, reader):
        name, flags, members = decode_members(reader)
        self.sequence += 1
        self.last_members = self.sequence, name, flags, members

    def receive_message(self, world, packet):
        if packet["type"] != CHANNEL_CHAT or packet["lang"] == 0xFF or not packet["channel_name"]:
            return
        guid = packet["sender_guid"]
        self.sequence += 1
        result = {"id": self.sequence, "channel": packet["channel_name"], "text": packet["message"],
                  "sender_guid": str(guid), "sender": packet["sender_name"] or self.player_name(world, guid),
                  "direction": "sent" if guid == world.char_guid else "received"}
        self.messages.append(result)
        emit_data(world, "channel_message", result)

    def player_name(self, world, guid):
        return world.char_name if guid == world.char_guid else world.social.names.get(guid)

    def _notice(self, since, name, codes, channel_id=0):
        for sequence, record in reversed(self.notices):
            if sequence <= since:
                break
            matched = record["channel"].casefold() == name.casefold()
            if channel_id and record["code"] == JOINED:
                matched = record["channel_id"] == channel_id
            if matched and record["code"] in codes:
                return record
        return None

    def _request(self, world, operation, name, send, codes, channel_id=0):
        since = self.sequence
        send()
        check = lambda: self._notice(since, name, codes, channel_id)
        world.play._wait(check, 4.0)
        reply = check() or {"channel": name, "status": "unconfirmed"}
        emit_data(world, "channel_result", dict(reply, operation=operation))

    def join(self, world, name, channel_id):
        found = self.joined.get(name.casefold()) if not channel_id else next(
            (row for row in self.joined.values() if row["channel_id"] == channel_id), None)
        if found is not None:
            emit_data(world, "channel_result", dict(found, operation="join", status="already_joined"))
            return
        self._request(world, "join", name, lambda: world.join_channel(name, channel_id), JOIN_REPLIES, channel_id)

    def members(self, world, name, name_bytes):
        since = self.sequence
        world.send_packet(REQUEST_MEMBERS, bytes((len(name_bytes) << 1,)) + name_bytes)

        def reply():
            record = self.last_members
            return record if record and record[0] > since and record[1].casefold() == name.casefold() else None

        world.play._wait(lambda: reply() or self._notice(since, name, {NOT_MEMBER}), 4.0)
        observed = reply()
        if observed is not None:
            _, name, flags, members = observed
            rows = [{"guid": str(guid), "name": self.player_name(world, guid), "realm_id": realm_id,
                     "flags": member_flags} for guid, realm_id, member_flags in members]
            result = {"channel": name, "status": "confirmed", "flags": flags, "members": rows}
        else:
            result = dict(self._notice(since, name, {NOT_MEMBER}) or {"channel": name, "status": "unconfirmed"},
                          members=[])
        emit_data(world, "channel_members", result)

    def say(self, world, name, text):
        _utf8(text, "message", 255)
        since = self.sequence
        world.send_channel_chat(name, text)

        def echoed():
            return next((row for row in reversed(self.messages)
                         if row["id"] > since and row["direction"] == "sent" and row["text"] == text
                         and row["channel"].casefold() == name.casefold()), None)

        world.play._wait(lambda: echoed() or self._notice(since, name, SAY_FAILURES), 4.0)
        echo = echoed()
        if echo:
            result = {"channel": echo["channel"], "status": "confirmed", "message_id": echo["id"]}
        else:
            result = self._notice(since, name, SAY_FAILURES) or {"channel": name, "status": "unconfirmed"}
        emit_data(world, "channel_result", dict(result, operation="say"))

    def execute(self, world, verb, line):
        args = line.split(maxsplit=1)[1:]
        name, tail = _name_and_rest(args[0] if args else "")
        if verb == "channels":
            if args:
                raise ValueError("channels does not take arguments")
            emit_data(world, "channels", {"channels": sorted(self.joined.values(), key=lambda row: row["channel"].casefold())})
            return
        if verb == "channel-history":
            if tail:
                raise ValueError("usage: channel-history [NAME]")
            rows = [row for row in self.messages if not name or row["channel"].casefold() == name.casefold()]
            emit_data(world, "channel_history", {"messages": rows})
            return

        name_bytes = _utf8(name, "channel name", 127)
        if verb == "join-channel":
            channel_id = int(tail) if tail else 0
            if not 0 <= channel_id <= 0xFFFFFFFF:
                raise ValueError("channel ID is out of range")
            self.join(world, name, channel_id)
        elif verb == "channel-say":
            self.say(world, name, tail)
        elif tail:
            raise ValueError(f"usage: {verb} NAME")
        elif verb == "channel-members":
            self.members(world, name, name_bytes)
        else:
            member = self.joined.get(name.casefold(), {})
            body = struct.pack("<IB", member.get("channel_id", 0), len(name_bytes) << 1) + name_bytes
            self._request(world, "leave", name, lambda: world.send_packet(LEAVE, body), {LEFT, NOT_MEMBER})
