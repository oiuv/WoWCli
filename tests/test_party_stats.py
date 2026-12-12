import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, WorldClient, run_verb
from wowcli.gameplay import party, party_stats


GUID = (7 << 56) + 20


def packet(mask, payload, low=20):
    return b"\x80\x80\x06" + struct.pack("<IBI", mask, low ^ 1, len(payload)) + payload


def full(pet=False):
    body = struct.pack("<H2B2IB5H3h", 15, 1, 0, 0, 15999, 3, 25, 100, 90, 1519, 0, -8792, 342, 117)
    body += struct.pack("<BQI", 1, 5, 64)
    body += struct.pack("<IBIBf", 44, 8, 1, 1, 1.5)
    body += bytes(9)  # Second updated slot was cleared.
    mask = party_stats.FULL_PLAYER
    if pet:
        mask |= 0x005FE000
        body += struct.pack("<Q", 530) + b"Boar\0"
        body += struct.pack("<HIIBHHBQI", 3, 138, 150, 2, 71, 100, 1, 0, 64)
    bits = BitWriter()
    bits.bits(2, 23)
    body += struct.pack("<I", 16) + bits.flush() + struct.pack("<HH", 34, 75)
    return packet(mask, body)


class PartyStatsTests(unittest.TestCase):
    def setUp(self):
        self.state = party.Party()
        self.state.rosters[0] = {"guid": "50", "slot": 0, "members": [{"guid": str(GUID), "name": "Hunter"}]}
        self.world = SimpleNamespace(party=self.state, emit=Mock(), group_member_stats=Mock(),
                                     resolve_target=lambda name: GUID if name == "Hunter" else None,
                                     play=SimpleNamespace(_wait=lambda check, _: check()))

    def query(self):
        run_verb(self.world, None, "group-member Hunter", strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("group_member",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def receive(self, body):
        self.state.receive(self.world, 0x0A9A, ByteReader(body))

    def test_request_and_complete_player_pet_aura_and_phase_rows(self):
        self.world.send_packet = Mock()
        WorldClient.group_member_stats(self.world, 0, GUID)
        self.world.send_packet.assert_called_once_with(0x0806, bytes.fromhex("00 a0 15 06"))
        self.world.group_member_stats.side_effect = lambda *_: self.receive(full(True))
        result = self.query()
        self.assertEqual((result["status"], result["guid"], result["health"]), ("online", str(GUID), 0))
        self.assertTrue(result["dead"] and result["ghost"] and result["pvp"])
        self.assertEqual(result["position"], [-8792, 342, 117])
        self.assertEqual(result["phases"], [34, 75])
        self.assertEqual(result["aura_updates"][0]["amounts"], [1.5])
        self.assertEqual(result["aura_updates"][1]["slot"], 2)
        self.assertEqual(result["aura_updates"][1]["spell_id"], 0)
        self.assertEqual(result["pet"]["name"], "Boar")
        self.assertEqual(result["pet"]["health"], 138)
        self.assertEqual(result["pet"]["guid"], "530")
        self.world.group_member_stats.side_effect = lambda *_: self.receive(full())
        self.assertIsNone(self.query()["pet"])

    def test_offline_partial_unrelated_and_regrouped_data(self):
        self.world.group_member_stats.side_effect = lambda *_: self.receive(packet(1, b"\0\0"))
        self.assertEqual(self.query()["status"], "offline")

        def unrelated(*_):
            self.receive(packet(1, b"\0\0", 13))
            self.receive(packet(5, struct.pack("<HI", 1, 45)))

        self.world.group_member_stats.side_effect = unrelated
        self.assertEqual(self.query()["status"], "unconfirmed")
        self.world.group_member_stats.side_effect = lambda *_: self.state.rosters.clear()
        self.assertEqual(self.query()["status"], "group_changed")
        self.assertIsNone(self.state.stats.target)

    def test_missing_member_and_broken_replies(self):
        with self.assertRaises(ValueError):
            run_verb(self.world, None, "group-member Stranger", strict=True)
        self.world.group_member_stats.assert_not_called()
        for data in (full()[:-1], full() + b"x", packet(0x1001, struct.pack("<HBQI", 1, 1, 4, 2)),
                     packet(0x1000001, struct.pack("<HI", 1, 0) + b"\xff" * 3)):
            with self.assertRaises(ValueError):
                self.receive(data)
        self.world.emit.assert_not_called()
