"""Observe and reply to native player whispers in a 18414 session."""

from collections import deque

from wowcli.session import emit_data


COMMANDS = {"whisper", "whispers", "reply"}
NOTICES = {0x1082: "not_found", 0x061A: "ambiguous_name"}
INCOMING, OUTGOING = 7, 9
ADDON_LANGUAGE = 0xFF


def decode_notice(opcode, reader):
    length = reader.read_bits(9)
    if reader.remaining() != length + 1:
        raise ValueError("invalid whisper notice length")
    name = reader.read_string(length).decode("utf-8", errors="replace")
    if reader.read_u8() != 0:
        raise ValueError("missing whisper notice terminator")
    return NOTICES[opcode], name


class Whispers:
    def __init__(self):
        self.messages = deque(maxlen=100)
        self.last_incoming = None
        self.last_notice = None
        self.sequence = 0

    def describe(self, world, row):
        message_id, direction, guid, text = row
        return {"id": message_id, "direction": direction, "guid": str(guid),
                "player": world.social.names.get(guid), "text": text}

    def receive_message(self, world, packet):
        kind, guid = packet["type"], packet["sender_guid"]
        if kind not in (INCOMING, OUTGOING) or not guid or packet["lang"] == ADDON_LANGUAGE:
            return
        # The server puts the correspondent in the sender field for both packet types.
        direction = "received" if kind == INCOMING else "sent"
        self.sequence += 1
        row = self.sequence, direction, guid, packet["message"]
        self.messages.append(row)
        if kind == INCOMING:
            self.last_incoming = guid
        emit_data(world, "whisper_message", self.describe(world, row))

    def receive_notice(self, world, opcode, reader):
        status, name = decode_notice(opcode, reader)
        self.sequence += 1
        self.last_notice = self.sequence, status, name
        emit_data(world, "whisper_notice", {"status": status, "target": name})

    def history(self, world, target):
        rows = list(self.messages)
        if target and target.isdecimal():
            rows = [row for row in rows if row[2] == int(target)]
        world.social.resolve_names(world, dict.fromkeys(row[2] for row in rows))
        messages = [self.describe(world, row) for row in rows]
        if target and not target.isdecimal():
            messages = [row for row in messages if (row["player"] or "").casefold() == target.casefold()]
        emit_data(world, "whispers", {"messages": messages})

    def send(self, world, target, text):
        for value, label, limit in ((target, "recipient", 511), (text, "message", 255)):
            if not value or any(char in value for char in "\x00\r\n") or len(value.encode("utf-8")) > limit:
                raise ValueError(f"whisper {label} requires 1 to {limit} UTF-8 bytes and no NUL or newline")
        start = self.sequence
        target_key = target.casefold()
        requested = set()
        result = {"status": "unconfirmed", "target": target}

        def received():
            if self.last_notice:
                number, status, name = self.last_notice
                if number > start and name.casefold() == target_key:
                    result.update(status=status)
                    return True
            for message_id, direction, guid, echoed_text in reversed(self.messages):
                if message_id <= start:
                    break
                if direction != "sent" or echoed_text != text:
                    continue
                if guid not in requested and guid not in world.social.names:
                    world.query_player_name(guid)
                    requested.add(guid)
                if (world.social.names.get(guid) or "").casefold() == target_key:
                    result.update(status="confirmed", guid=str(guid), message_id=message_id)
                    return True
            return False

        world.send_chat("whisper", text, target=target)
        world.play._wait(received, 4.0)
        emit_data(world, "whisper_result", result)

    def execute(self, world, verb, line):
        args = line.strip().split(maxsplit=1)[1:]
        if verb == "whispers":
            if args and len(args[0].split()) != 1:
                raise ValueError("usage: whispers [NAME_OR_GUID]")
            self.history(world, args[0] if args else None)
            return
        if verb == "whisper":
            parts = args[0].split(maxsplit=1) if args else []
            if len(parts) != 2:
                raise ValueError("usage: whisper NAME TEXT")
            self.send(world, *parts)
            return
        if not args:
            raise ValueError("usage: reply TEXT")
        guid = self.last_incoming
        if guid is None:
            raise ValueError("no incoming player whisper to reply to")
        world.social.resolve_names(world, [guid])
        target = world.social.names.get(guid)
        if not target:
            raise ValueError(f"could not resolve the last whisper sender ({guid})")
        self.send(world, target, args[0])
