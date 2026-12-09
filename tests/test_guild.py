import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

from wowcli.cli import (BitWriter, ByteReader, TrackedObject, UF_OBJECT_DATA,
                        UF_PLAYER_GUILD_LEVEL, UF_PLAYER_GUILD_RANK_ID, WorldClient, run_verb)
from wowcli.gameplay import guild, guild_members


PLAYER = 0x0700000000000013
GUILD = 0x1FF0000000000031


def profile_packet():
    bits = BitWriter()
    bits.bit(0)
    bits.bit(1)
    bits.bits(1, 21)
    for bit in (0, 0, 0, 1):
        bits.bit(bit)
    bits.bits(6, 7)
    for bit in (0, 0, 1, 1):
        bits.bit(bit)
    bits.bits(5, 7)
    for bit in (0, 1, 0, 0, 1, 0, 1):
        bits.bit(bit)
    return (bits.flush() + struct.pack("<IIBIIII", 2, 6, 0x1E, 4, 1, 0, 4) + b"MemberGuild"
            + struct.pack("<II", 7, 3) + bytes((0xF1, 0x30, 0xF1, 0x30, 0x1E)))


def roster_packet():
    bits = BitWriter()
    bits.bits(1, 17)
    bits.bits(7, 10)
    bits.bits(6, 8)
    bits.bit(0)
    bits.bit(0)
    bits.bits(5, 8)
    for bit in (1, 1, 0):
        bits.bit(bit)
    bits.bits(4, 6)
    for bit in (0, 0, 0, 0, 0):
        bits.bit(bit)
    bits.bits(6, 11)
    return (bits.flush() + struct.pack("<BI", 2, 17) + b"Leaf" + b"\x12"
            + struct.pack("<6IBBIIQ", 1, 755, 31, 0, 0, 0, 5, 1, 141, 0, 100) + b"secret"
            + struct.pack("<fBIIB", 0.0, 0, 4, 1, 6) + b"Ready"
            + struct.pack("<QIII", 15, 32, 1, 0) + b"Roster" + bytes(4) + b"Welcome" + bytes(4))


class GuildTests(unittest.TestCase):
    def setUp(self):
        self.player = TrackedObject(PLAYER, 4)
        self.world = SimpleNamespace(char_guid=PLAYER, emit=Mock(), send_packet=Mock(),
                                     guild=guild.Guild(), play=SimpleNamespace(me=lambda: self.player))

    def result(self, event):
        current = self.world.emit.call_args
        self.assertEqual(current.args, (event,))
        return json.loads(current.kwargs["data"])

    def test_early_system_chat_uses_the_world_chat_type_table(self):
        bits = BitWriter()
        bits.bits(0b10010011, 8)
        bits.bits(0, 8)     # Group GUID
        bits.bit(0)
        bits.bits(0, 8)     # Receiver GUID
        bits.bits(0b011, 3)
        bits.bits(0, 8)     # Sender GUID
        bits.bits(0b10, 2)
        bits.bits(7, 12)
        bits.bits(0b110, 3)
        bits.bits(0, 8)     # Guild GUID
        client = object.__new__(WorldClient)
        result = client._parse_messagechat(bits.flush() + b"\x00Welcome")
        self.assertEqual((result["type_name"], result["message"]), ("SYSTEM", "Welcome"))

    def test_no_guild_reports_without_sending_packet(self):
        run_verb(self.world, None, "guild-info", strict=True)
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.result("guild_info"), {"status": "not_in_guild", "guild": None})

    def test_profile_and_roster_wire_order(self):
        self.assertEqual(guild.encode_query(BitWriter, PLAYER, GUILD), bytes.fromhex("80 1b 06 1e 12 f1 30"))
        guid, profile = guild.decode_profile(ByteReader(profile_packet()))
        self.assertEqual(guid, str(GUILD))
        self.assertEqual(profile["name"], "Guild")
        self.assertEqual(profile["ranks"], [{"id": 4, "order": 0, "name": "Member"}])
        roster = guild.decode_roster(ByteReader(roster_packet()))
        self.assertEqual((roster["motd"], roster["description"], roster["account_count"]), ("Welcome", "Roster", 1))
        row = roster["members"][0]
        self.assertEqual((row["guid"], row["online"], row["public_note"]), (str(PLAYER), True, "Ready"))
        self.assertEqual(row["professions"], [{"rank": 1, "skill_id": 755, "value": 31}])
        self.assertNotIn("secret", json.dumps(roster))

    def test_officer_roster_stops_when_the_realm_denies_note_access(self):
        self.player.fields.update({UF_OBJECT_DATA: GUILD & 0xFFFFFFFF, UF_OBJECT_DATA + 1: GUILD >> 32,
                                   UF_PLAYER_GUILD_RANK_ID: 4})
        reply = struct.pack("<IIII", 4, 0, 0, 0x40) + (8 << 3).to_bytes(3, "big") + bytes(64)

        def wait(predicate, _timeout):
            self.world.guild.receive(self.world, guild.PERMISSIONS_REPLY, ByteReader(reply))
            return predicate()

        self.world.play._wait = wait
        run_verb(self.world, None, "guild-roster officer", strict=True)
        self.world.send_packet.assert_called_once_with(guild.PERMISSIONS)
        self.assertEqual(self.result("guild_roster")["status"], "permission_denied")

    def test_officer_roster_uses_the_verified_view_right(self):
        self.player.fields.update({UF_OBJECT_DATA: GUILD & 0xFFFFFFFF, UF_OBJECT_DATA + 1: GUILD >> 32,
                                   UF_PLAYER_GUILD_RANK_ID: 4})
        reply = struct.pack("<IIII", 4, 0, 0, 0x4040) + (8 << 3).to_bytes(3, "big") + bytes(64)

        def wait(predicate, _timeout):
            if self.world.guild.permissions_rank is not None:
                self.world.guild.receive(self.world, guild.PERMISSIONS_REPLY, ByteReader(reply))
            else:
                self.world.guild.receive(self.world, guild.QUERY_REPLY, ByteReader(profile_packet()))
                self.world.guild.receive(self.world, guild.ROSTER_REPLY, ByteReader(roster_packet()))
            return predicate()

        self.world.play._wait = wait
        run_verb(self.world, None, "guild-roster officer", strict=True)
        row = self.result("guild_roster")["members"][0]
        self.assertEqual(row["officer_note"], "secret")

    def test_rank_assignment_respects_order_with_noncontiguous_ids(self):
        state = guild_members.GuildMembers()
        snapshot = {"guild": {"ranks": [{"id": 0, "order": 0}, {"id": 8, "order": 1},
                                       {"id": 19, "order": 2}, {"id": 13, "order": 3}]}}
        actor, target = {"rank_id": 8}, {"rank_id": 13}
        self.assertEqual(state._rank_request(snapshot, actor, target, "guild-rank", ["0"]),
                         {"status": "rank_too_high"})
        self.assertEqual(state._rank_request(snapshot, actor, target, "guild-rank", ["19"]),
                         {"rank_id": 19, "index": 2})

    def test_roster_reports_confirmed_online_members_by_rank_name(self):
        self.player.fields.update({UF_OBJECT_DATA: GUILD & 0xFFFFFFFF, UF_OBJECT_DATA + 1: GUILD >> 32,
                                   UF_PLAYER_GUILD_LEVEL: 7, UF_PLAYER_GUILD_RANK_ID: 4})

        def wait(predicate, _timeout):
            self.assertFalse(predicate())
            self.world.guild.receive(self.world, guild.ROSTER_REPLY, ByteReader(roster_packet()))
            self.assertFalse(predicate())
            self.world.guild.receive(self.world, guild.QUERY_REPLY, ByteReader(profile_packet()))
            return predicate()

        self.world.play._wait = wait
        run_verb(self.world, None, "guild-roster online", strict=True)
        self.world.send_packet.assert_has_calls([call(guild.QUERY, bytes.fromhex("80 1b 06 1e 12 f1 30")),
                                                 call(guild.ROSTER)])
        result = self.result("guild_roster")
        self.assertEqual((result["status"], result["guild"]["level"]), ("confirmed", 7))
        self.assertEqual((result["members"][0]["name"], result["members"][0]["rank"]), ("Leaf", "Member"))
        self.assertIsNone(self.world.guild.pending)
