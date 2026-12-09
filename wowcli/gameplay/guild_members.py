"""Guild invitations and member management for the build 18414 world session."""

import json
import shlex
import struct

from wowcli.gameplay.guild import membership
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


USAGE = {
    "guild-invite": "NAME",
    "guild-invitation": "",
    "guild-accept": "",
    "guild-decline": "",
    "guild-promote": "MEMBER",
    "guild-demote": "MEMBER",
    "guild-rank": "MEMBER RANK_ID",
    "guild-note": "MEMBER public|officer TEXT",
    "guild-kick": "MEMBER confirm=1",
    "guild-leave": "confirm=1",
    "guild-lead": "MEMBER confirm=1",
}
COMMANDS = USAGE.keys()
INVITE, ACCEPT, DECLINE, LEAVE, LEAD = 0x0869, 0x18A2, 0x147B, 0x04D8, 0x1A83
PROMOTE, DEMOTE, ASSIGN, NOTE, KICK = 0x0571, 0x1553, 0x05D0, 0x05DA, 0x0CD8
INVITATION, INVITE_CANCEL, INVITE_DECLINED, COMMAND_RESULT, NOTE_UPDATE = 0x0F71, 0x0FE1, 0x1AF9, 0x0EF1, 0x0BE1
REPLIES = {INVITATION, INVITE_CANCEL, INVITE_DECLINED, COMMAND_RESULT, NOTE_UPDATE}
INVITE_RESULT, LEAVE_RESULT, KICK_RESULT, LEAD_RESULT, NOTE_RESULT = 1, 3, 8, 10, 19
RANK_RESULTS = (6, 7)
RANK_WIRE = {
    "guild-promote": (PROMOTE, (6, 0, 4, 3, 1, 7, 2, 5), (1, 7, 2, 5, 3, 4, 0, 6)),
    "guild-demote": (DEMOTE, (3, 6, 0, 2, 7, 5, 4, 1), (7, 4, 2, 5, 1, 3, 0, 6)),
    "guild-rank": (ASSIGN, (2, 3, 1, 6, 0, 4, 7, 5), (7, 3, 2, 5, 6, 0, 4, 1)),
}
ERRORS = {1: "internal_error", 2: "already_in_guild", 3: "already_in_guild", 4: "already_invited",
          5: "already_invited", 6: "invalid_name", 8: "permission_denied", 9: "not_in_guild",
          10: "not_in_guild", 11: "player_not_found", 12: "not_allied", 13: "rank_too_high",
          14: "rank_too_low", 19: "ignoring_inviter", 36: "trial_account", 37: "guild_protected"}


def _text(reader, size):
    return reader.read_string(size).decode("utf-8", errors="replace")


def decode_invitation(reader):
    new, old = PacketGuid(), PacketGuid()
    new.masks(reader, (4,))
    guild_size = reader.read_bits(7)
    old.masks(reader, (4,))
    new.masks(reader, (6,))
    old.masks(reader, (2, 1, 5, 7))
    new.masks(reader, (0,))
    old.masks(reader, (3,))
    new.masks(reader, (5,))
    old.masks(reader, (6,))
    inviter_size = reader.read_bits(6)
    new.masks(reader, (1, 3))
    old.masks(reader, (0,))
    new.masks(reader, (7,))
    old_size = reader.read_bits(7)
    new.masks(reader, (2,))

    new.seqs(reader, (1,))
    reader.read_u32()
    new.seqs(reader, (4,))
    inviter = _text(reader, inviter_size)
    reader.read_u32()
    old.seqs(reader, (7,))
    new.seqs(reader, (0, 2))
    reader.read_u32()
    old.seqs(reader, (2, 5))
    level = reader.read_u32()
    reader.read_u32()
    new.seqs(reader, (7, 3))
    old.seqs(reader, (4,))
    reader.read_u32()
    name = _text(reader, guild_size)
    realm = reader.read_u32()
    reader.read_u32()
    old.seqs(reader, (0,))
    reader.skip(old_size)
    new.seqs(reader, (5,))
    reader.read_u32()
    old.seqs(reader, (1,))
    new.seqs(reader, (6,))
    old.seqs(reader, (3, 6))
    if reader.remaining() or not new.value():
        raise ValueError("invalid guild invitation")
    return {"inviter": inviter, "guild_name": name, "guild_guid": str(new.value()), "guild_level": level,
            "realm_id": realm}


def decode_result(reader):
    command, code = reader.read_u32(), reader.read_u32()
    parameter = _text(reader, reader.read_bits(8))
    if reader.remaining():
        raise ValueError("unexpected guild result trailer")
    return {"command_code": command, "result_code": code, "parameter": parameter}


def decode_note(reader):
    guid = PacketGuid()
    guid.masks(reader, (2,))
    size, public = reader.read_bits(8), bool(reader.read_bit())
    guid.masks(reader, (5, 0, 4, 3, 1, 6, 7))
    guid.seqs(reader, (7, 5, 0, 1))
    note = _text(reader, size)
    guid.seqs(reader, (3, 6, 4, 2))
    if reader.remaining():
        raise ValueError("unexpected guild note trailer")
    return str(guid.value()), public, note


def encode_name(writer, name):
    encoded = name.encode("utf-8")
    if not encoded or len(encoded) > 63 or not name.isprintable():
        raise ValueError("use a printable character name within 63 UTF-8 bytes")
    bits = writer()
    bits.bits(len(encoded), 9)
    return bits.flush() + encoded


def encode_note(writer, pack, guid, public, value):
    encoded = value.encode("utf-8")
    if len(encoded) > 255 or (value and not value.isprintable()):
        raise ValueError("guild notes must be printable and fit in 255 UTF-8 bytes")
    parts = guid.to_bytes(8, "little")
    bits = writer()
    bits.bit(bool(parts[1]))
    bits.bits(len(encoded), 8)
    bits.bit(bool(parts[4]))
    bits.bit(bool(parts[2]))
    bits.bit(public)
    for index in (3, 5, 0, 6, 7):
        bits.bit(bool(parts[index]))
    return bits.flush() + pack(guid, (), (5, 1, 6)) + encoded + pack(guid, (), (0, 7, 4, 3, 2))


def _member(rows, requested):
    exact = requested.casefold()
    matches = [row for row in rows if row["name"].casefold() == exact or row["guid"] == requested]
    if len(matches) != 1:
        raise ValueError("choose an exact member name or GUID from guild-roster")
    return matches[0]


def _rank_ids(snapshot):
    return [row["id"] for row in sorted(snapshot["guild"].get("ranks", ()), key=lambda row: row["order"])]


class GuildMembers:
    def __init__(self):
        self.invitation = None
        self.results = {}
        self.pending_note = None
        self.note_received = False

    def receive(self, world, opcode, reader):
        if opcode == INVITATION:
            self.invitation = decode_invitation(reader)
            world.emit("guild_invite", frm=self.invitation["inviter"], guild=json.dumps(self.invitation["guild_name"]))
            emit_data(world, "guild_invitation", self.invitation)
        elif opcode == INVITE_CANCEL:
            self.invitation = None
        elif opcode == INVITE_DECLINED:
            size, automatic = reader.read_bits(6), bool(reader.read_bit())
            player, realm = _text(reader, size), reader.read_u32()
            if reader.remaining():
                raise ValueError("unexpected guild decline trailer")
            emit_data(world, "guild_invitation_declined", {"name": player, "realm_id": realm, "automatic": automatic})
        elif opcode == COMMAND_RESULT:
            reply = decode_result(reader)
            self.results[reply["command_code"]] = reply
        elif self.pending_note is not None and decode_note(reader) == self.pending_note:
            self.note_received = True

    def _send(self, world, command_codes, opcode, body=b""):
        for code in command_codes:
            self.results.pop(code, None)
        world.send_packet(opcode, body)

    def _result(self, codes, target=None):
        return next((self.results[code] for code in codes if code in self.results
                     and (not target or not self.results[code]["parameter"]
                          or self.results[code]["parameter"].casefold() == target.casefold())), None)

    @staticmethod
    def _outcome(result, reply, confirmed):
        if reply:
            result.update(reply)
            if reply["result_code"]:
                return dict(result, status="rejected", reason=ERRORS.get(reply["result_code"], "unknown"))
        return dict(result, status=confirmed)

    def _invite(self, world, writer, name):
        codes = (INVITE_RESULT,)
        self._send(world, codes, INVITE, encode_name(writer, name))
        world.play._wait(lambda: self._result(codes, name) is not None, 6.0)
        response = self._result(codes, name)
        return self._outcome({"name": name}, response, "invitation_sent" if response else "unconfirmed")

    def _respond(self, world, fields, accept):
        if membership(world, fields[0]):
            return {"status": "already_in_guild"}
        invite = self.invitation
        if invite is None:
            return {"status": "no_invitation"}
        if not accept:
            world.send_packet(DECLINE)
            self.invitation = None
            return dict(invite, status="decline_sent")
        world.send_packet(ACCEPT)
        world.emit("guild_accept")
        joined = world.play._wait(lambda: str(membership(world, fields[0])) == invite["guild_guid"], 6.0)
        if joined:
            self.invitation = None
        return dict(invite, status="joined" if joined else "unconfirmed")

    def _leave(self, world, fields, snapshot):
        actor = _member(snapshot["members"], str(world.char_guid))
        if actor["rank_id"] == 0:
            return {"status": "leader_must_transfer", "guild_guid": snapshot["guild"]["guid"]}
        codes = (LEAVE_RESULT,)
        self._send(world, codes, LEAVE)
        left = world.play._wait(lambda: not membership(world, fields[0]) or
                                (self._result(codes) and self._result(codes)["result_code"]), 6.0)
        confirmed = left and not membership(world, fields[0])
        return self._outcome({"guild_guid": snapshot["guild"]["guid"]}, self._result(codes),
                             "left" if confirmed else "unconfirmed")

    def _edit_note(self, world, writer, pack, target, kind, text):
        if kind not in {"public", "officer"}:
            raise ValueError("use a public or officer note")
        public = kind == "public"
        codes = (NOTE_RESULT,)
        payload = encode_note(writer, pack, int(target["guid"]), public, text)
        self.pending_note, self.note_received = (target["guid"], public, text), False
        try:
            self._send(world, codes, NOTE, payload)
            world.play._wait(lambda: self.note_received or self._result(codes) is not None, 6.0)
        finally:
            self.pending_note = None
        result = {"member": target["name"], "member_guid": target["guid"], "note_type": kind}
        return self._outcome(result, self._result(codes), "updated" if self.note_received else "unconfirmed")

    def _rank_request(self, snapshot, actor, target, verb, extra):
        ranks = _rank_ids(snapshot)
        if actor["rank_id"] not in ranks or target["rank_id"] not in ranks:
            raise ValueError("the current guild rank order is unavailable")
        current = ranks.index(target["rank_id"])
        if verb == "guild-rank":
            rank = int(extra[0])
            if rank not in ranks:
                raise ValueError("choose a rank ID from guild-info")
            wanted = ranks.index(rank)
        else:
            wanted = current + (1 if verb == "guild-demote" else -1)
        if not 0 <= wanted < len(ranks):
            return {"status": "no_rank_in_direction"}
        if wanted == current:
            return {"status": "unchanged", "rank_id": target["rank_id"]}
        actor_rank = ranks.index(actor["rank_id"])
        if current <= actor_rank or wanted <= actor_rank:
            return {"status": "rank_too_high"}
        return {"rank_id": ranks[wanted], "index": wanted}

    def _change_member(self, world, writer, pack, fields, verb, args, snapshot):
        actor = _member(snapshot["members"], str(world.char_guid))
        target = _member(snapshot["members"], args[0])
        guid = int(target["guid"])
        result = {"member": target["name"], "member_guid": target["guid"]}

        if verb == "guild-note":
            return self._edit_note(world, writer, pack, target, args[1], args[2])
        if actor["guid"] == target["guid"]:
            raise ValueError("select another guild member")

        if verb == "guild-kick":
            if target["rank_id"] == 0:
                return dict(result, status="cannot_remove_leader")
            codes, opcode = (KICK_RESULT,), KICK
            body = pack(guid, (7, 3, 4, 2, 5, 6, 1, 0), (0, 2, 5, 6, 7, 1, 4, 3))
        elif verb == "guild-lead":
            if actor["rank_id"] != 0:
                return dict(result, status="not_guild_leader")
            codes, opcode = (LEAD_RESULT,), LEAD
            body = encode_name(writer, target["name"])
            result["rank_id"] = 0
        else:
            new_rank = self._rank_request(snapshot, actor, target, verb, args[1:])
            if "status" in new_rank:
                return dict(result, **new_rank)
            codes = RANK_RESULTS
            opcode, masks, order = RANK_WIRE[verb]
            body = struct.pack("<I", new_rank["index"]) if verb == "guild-rank" else b""
            body += pack(guid, masks, order)
            result["rank_id"] = new_rank["rank_id"]

        self._send(world, codes, opcode, body)
        after = world.guild.read(world, writer, fields)
        status = "unconfirmed"
        if after["guild"] and after["guild"]["guid"] == snapshot["guild"]["guid"] and after.get("members") is not None:
            member = next((row for row in after["members"] if row["guid"] == target["guid"]), None)
            if verb == "guild-kick" and member is None:
                status = "removed"
            elif member and member["rank_id"] == result.get("rank_id"):
                if verb != "guild-lead" or after["guild"]["rank_id"] != 0:
                    status = "transferred" if verb == "guild-lead" else "rank_changed"
        return self._outcome(result, self._result(codes, target["name"]), status)

    def execute(self, world, writer, pack, fields, verb, line):
        args = shlex.split(line)[1:]
        usage = USAGE[verb]
        if len(args) != len(usage.split()) or ("confirm=1" in usage and args[-1] != "confirm=1"):
            raise ValueError(f"usage: {verb} {usage}".rstrip())
        if verb == "guild-invitation":
            emit_data(world, "guild_invitation_state", {"invitation": self.invitation})
            return

        if verb in {"guild-accept", "guild-decline"}:
            result = self._respond(world, fields, verb == "guild-accept")
        elif not membership(world, fields[0]):
            result = {"status": "not_in_guild"}
        elif verb == "guild-invite":
            result = self._invite(world, writer, args[0])
        else:
            snapshot = world.guild.read(world, writer, fields)
            if not snapshot.get("members"):
                result = {"status": "roster_unconfirmed"}
            elif verb == "guild-leave":
                result = self._leave(world, fields, snapshot)
            else:
                result = self._change_member(world, writer, pack, fields, verb, args, snapshot)
        emit_data(world, "guild_member_result", dict(result, command=verb))
