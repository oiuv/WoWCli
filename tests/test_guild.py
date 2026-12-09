import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

from wowcli.cli import (BitWriter, ByteReader, TrackedObject, UF_OBJECT_DATA,
                        UF_PLAYER_GUILD_LEVEL, UF_PLAYER_GUILD_RANK_ID, run_verb)
from wowcli.gameplay import guild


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
