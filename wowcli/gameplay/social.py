"""Manage character contacts through the realm's 18414 social list."""

import shlex
import struct

from wowcli.session import emit_data


CONTACT_LIST_REQUEST, CONTACT_LIST, FRIEND_STATUS = 0x0BB4, 0x1F22, 0x0532
ADD_FRIEND, DEL_FRIEND, ADD_IGNORE, DEL_IGNORE, SET_NOTE = 0x09A6, 0x1103, 0x0D20, 0x0737, 0x0937
REPLIES = {CONTACT_LIST, FRIEND_STATUS}
FRIEND, IGNORE, MUTE = 1, 2, 4
ONLINE, OFFLINE, ADDED_ONLINE, ADDED_OFFLINE = 2, 3, 6, 7
ADD_RESULTS = {
    ADD_FRIEND: {0: "server_error", 1: "list_full", 4: "not_found", 6: "added", 7: "added",
                 8: "already_listed", 9: "self", 10: "wrong_faction"},
    ADD_IGNORE: {0: "server_error", 11: "list_full", 12: "self", 13: "not_found",
                 14: "already_listed", 15: "added", 17: "ambiguous_name"},
}
COMMANDS = {"contacts", "friend-add", "friend-remove", "ignore-add", "ignore-remove", "contact-note"}


def _text(reader):
    return reader.read_cstr().decode("utf-8", errors="replace")


def _presence(reader, has_details=False):
    flags = reader.read_u8()
    data = {"online": bool(flags), "presence_flags": flags}
    if flags or has_details:
        data.update(area_id=reader.read_u32(), level=reader.read_u32(), class_id=reader.read_u32())
    return data


def decode_contacts(reader):
    mask, count = reader.read_u32(), reader.read_u32()
    if count > reader.remaining() // 21:
        raise ValueError("invalid contact count")
    contacts = {}
    for _ in range(count):
        guid = reader.read_u64()
        reader.skip(8)  # Realm fields.
        flags, note = reader.read_u32(), _text(reader)
        row = {"guid": str(guid), "friend": bool(flags & FRIEND), "ignored": bool(flags & IGNORE),
               "muted": bool(flags & MUTE), "note": note}
        if flags & FRIEND:
            row.update(_presence(reader))
        contacts[guid] = row
    if reader.remaining():
        raise ValueError("unexpected contact list trailer")
    return mask, contacts


def decode_status(reader):
    code, guid = reader.read_u8(), reader.read_u64()
    result = {"code": code, "guid": str(guid)}
    if code in (ADDED_ONLINE, ADDED_OFFLINE):
        result["note"] = _text(reader)
    if code in (ONLINE, ADDED_ONLINE):
        result.update(_presence(reader, has_details=True))
    elif code in (OFFLINE, ADDED_OFFLINE):
        result.update(online=False, presence_flags=0)
    if reader.remaining():
        raise ValueError("unexpected friend status trailer")
    return guid, result


class Contacts:
    def __init__(self):
        self.rows = {}
        self.names = {}
        self.mask = None
        self.pending = None
        self.reply = None

    def receive(self, world, opcode, reader):
        if opcode == CONTACT_LIST:
            self.mask, self.rows = decode_contacts(reader)
            return
        guid, result = decode_status(reader)
        code = result["code"]
        if code in (ONLINE, OFFLINE):
            emit_data(world, "contact_presence", dict(result, name=self.names.get(guid)))
        elif self.pending is not None:
            codes, target = self.pending
            if code in codes and (target is None or guid == target):
                self.reply = result

    def refresh(self, world):
        previous = self.rows
        world.send_packet(CONTACT_LIST_REQUEST, struct.pack("<I", 1))
        return world.play._wait(lambda: self.rows is not previous, 5.0)

    def resolve_names(self, world, guids):
        missing = [guid for guid in guids if guid not in self.names]
        for guid in missing:
            world.query_player_name(guid)
        if missing:
            world.play._wait(lambda: all(guid in self.names for guid in missing), 5.0)

    def describe(self, guid):
        return dict(self.rows[guid], name=self.names.get(guid))

    def find(self, world, target, flag=None):
        options = [guid for guid, row in self.rows.items() if flag is None or row[flag]]
        if target.isdecimal():
            guid = int(target)
            return guid if guid in options else None
        self.resolve_names(world, options)
        target = target.casefold()
        return next((guid for guid in options if (self.names.get(guid) or "").casefold() == target), None)

    def request_result(self, world, opcode, payload, codes, guid=None):
        self.reply = None
        self.pending = codes, guid
        try:
            world.send_packet(opcode, payload)
            world.play._wait(lambda: self.reply is not None, 5.0)
            return self.reply
        finally:
            self.pending = None

    def add(self, world, name, flag, opcode):
        guid = self.find(world, name, flag)
        if guid is not None:
            return {"status": "already_listed", "contact": self.describe(guid)}
        # Some realms apply the supplied note even when the friend already exists.
        if opcode == ADD_FRIEND and any(row["friend"] and guid not in self.names for guid, row in self.rows.items()):
            return {"status": "unconfirmed"}
        payload = name.encode("utf-8") + (bytes(2) if opcode == ADD_FRIEND else bytes(1))
        codes = ADD_RESULTS[opcode]
        reply = self.request_result(world, opcode, payload, codes)
        if reply is None:
            return {"status": "unconfirmed"}
        outcome = dict(reply, status=codes[reply["code"]])
        if outcome["status"] in ("added", "already_listed"):
            guid = int(reply["guid"])
            if not self.refresh(world) or not self.rows.get(guid, {}).get(flag):
                return dict(outcome, status="unconfirmed")
            self.resolve_names(world, [guid])
            resolved = self.names.get(guid)
            if resolved and resolved.casefold() != name.casefold():
                return dict(outcome, status="unconfirmed")
            outcome["contact"] = self.describe(guid)
        return outcome

    def remove(self, world, guid, flag, opcode, code):
        reply = self.request_result(world, opcode, struct.pack("<Q", guid), {code}, guid)
        if reply is None or not self.refresh(world) or self.rows.get(guid, {}).get(flag):
            return {"status": "unconfirmed", "guid": str(guid)}
        return dict(reply, status="removed")

    def set_note(self, world, guid, note):
        world.send_packet(SET_NOTE, struct.pack("<Q", guid) + note.encode("utf-8") + bytes(1))
        if not self.refresh(world) or self.rows.get(guid, {}).get("note") != note:
            return {"status": "unconfirmed", "guid": str(guid)}
        return {"status": "updated", "contact": self.describe(guid)}

    def execute(self, world, command, line):
        args = shlex.split(line)[1:]
        wanted = {"contacts": 0, "contact-note": 2}.get(command, 1)
        if len(args) != wanted or any("\x00" in arg for arg in args):
            raise ValueError(f"invalid arguments for {command}. Use help for the command syntax.")
        if command in ("friend-add", "ignore-add") and (not 1 <= len(args[0]) <= 15 or not args[0].isalpha()):
            raise ValueError("use a character name on the current realm")
        if command == "contact-note" and len(args[1]) > 48:
            raise ValueError("contact notes are limited to 48 characters")

        fresh = self.refresh(world)
        if command == "contacts":
            if fresh:
                self.resolve_names(world, self.rows)
            emit_data(world, "contacts", {"status": "current" if fresh else "unconfirmed",
                                          "mask": self.mask if fresh else None,
                                          "contacts": [self.describe(guid) for guid in self.rows] if fresh else []})
            return

        target = args[0]
        flag = "friend" if command.startswith("friend-") else "ignored"
        result = {"operation": command, "target": target}
        if not fresh:
            result.update(status="unconfirmed")
        elif command in ("friend-add", "ignore-add"):
            opcode = ADD_FRIEND if flag == "friend" else ADD_IGNORE
            result.update(self.add(world, target, flag, opcode))
        else:
            guid = self.find(world, target, None if command == "contact-note" else flag)
            if guid is None:
                result.update(status="not_listed")
            elif command == "contact-note":
                result.update(self.set_note(world, guid, args[1]))
            else:
                opcode, code = (DEL_FRIEND, 5) if flag == "friend" else (DEL_IGNORE, 16)
                result.update(self.remove(world, guid, flag, opcode, code))
        emit_data(world, "contact_result", result)
