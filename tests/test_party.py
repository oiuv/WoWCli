import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import party, party_packets as packets


class PartyTests(unittest.TestCase):
    def test_invitation_names_the_inviter_and_guid_identifies_the_recipient(self):
        bits = BitWriter()
        bits.bits(0, 18)
        bits.bits(6, 6)
        bits.bits(0b001, 3)
        bits.bits(0, 26)
        bits.bits(0b0100, 4)
        payload = bits.flush() + b"\x11" + bytes(20) + b"Aldric" + bytes(4)
        result = packets.decode_invitation(ByteReader(payload))
        self.assertEqual(result, {"inviter": "Aldric", "invited_guid": "16",
                                  "can_accept": True, "cross_realm": False})

    def test_roster_removal_decodes_without_optional_difficulty_and_loot(self):
        payload = bytes(5) + struct.pack("<BBiIB", 0x10, 1, -1, 42, 0)
        self.assertEqual(packets.decode_roster(ByteReader(payload)), (1, None))

    def test_leaving_instance_group_preserves_home_group(self):
        world = SimpleNamespace(char_guid=20, emit=Mock())
        state = party.Party()
        home = {"guid": "31", "leader_guid": "20", "loot_method": 3,
                "members": [{"guid": "20", "name": "Aldric"}]}
        instance = {"guid": "32", "leader_guid": "21", "loot_method": 4,
                    "members": [{"guid": "20", "name": "Aldric"}, {"guid": "21", "name": "Bram"}]}
        state._set_roster(world, 0, home)
        state._set_roster(world, 1, instance)
        self.assertEqual(world.group_guid, 32)
        state._set_roster(world, 1, None)
        self.assertEqual(world.group_guid, 31)
        self.assertEqual(world.group_members, {"aldric": 20})

    def test_ready_start_decodes_initiator_and_duration(self):
        payload = b"\x02\x10" + struct.pack("<I", 35000) + b"\x64\x11\x00"
        self.assertEqual(packets.decode_ready_start(ByteReader(payload)), ("101", "16", 35000))

    def test_only_named_pending_invitation_can_be_accepted(self):
        state = party.Party()
        state.invitation = {"inviter": "Aldric", "invited_guid": "16", "can_accept": True}
        world = SimpleNamespace(char_guid=16, party=state, group_accept=Mock())
        with self.assertRaisesRegex(ValueError, "different character"):
            party.execute(world, "accept", ["Bram"])
        world.group_accept.assert_not_called()
        self.assertEqual(state.invitation["inviter"], "Aldric")
