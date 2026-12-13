import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import ByteReader, run_verb
from wowcli.gameplay import party, party_packets


class RandomRollTests(unittest.TestCase):
    def setUp(self):
        self.state = party.Party()
        self.world = SimpleNamespace(party=self.state, char_name="Self", char_guid=10, send_packet=Mock(),
                                     emit=Mock(), play=SimpleNamespace(_wait=lambda check, _: check()))

    def receive(self, value=42, low=1, high=100, guid=10):
        payload = struct.pack("<IIIBB", value, low, high, 0x80, guid ^ 1)
        self.state.receive(self.world, 0x141A, ByteReader(payload))

    def roll(self, args=""):
        run_verb(self.world, None, "random-roll " + args, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("random_roll_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_solo_default_and_custom_ranges(self):
        self.world.send_packet.side_effect = lambda *_: self.receive()
        result = self.roll()
        self.world.send_packet.assert_called_once_with(0x08A3, struct.pack("<IIB", 100, 1, 0))
        self.assertEqual((result["status"], result["roll"], result["name"]), ("received", 42, "Self"))
        self.world.send_packet.side_effect = lambda *_: self.receive(5, 1, 6)
        self.assertEqual(self.roll("6")["roll"], 5)
        self.world.send_packet.side_effect = lambda *_: self.receive(0, 0, 10000)
        self.assertEqual(self.roll("0 10000")["roll"], 0)

    def test_broadcast_and_previous_roll_cannot_confirm_own_roll(self):
        self.state.rosters[1] = {"slot": 1, "members": [{"name": "Teammate", "guid": "20"}]}
        self.receive()
        self.world.send_packet.side_effect = lambda *_: self.receive(guid=20)
        self.assertEqual(self.roll()["status"], "unconfirmed")
        self.world.send_packet.assert_called_with(0x08A3, struct.pack("<IIB", 100, 1, 1))
        broadcast = self.world.emit.call_args_list[-2]
        self.assertEqual(broadcast.args, ("random_roll",))
        info = json.loads(broadcast.kwargs["data"])
        self.assertEqual((info["name"], info["own"]), ("Teammate", False))
        self.world.send_packet.side_effect = lambda *_: self.receive(1, 1, 6)
        self.assertEqual(self.roll("2 6")["status"], "unconfirmed")

    def test_bad_ranges_and_malformed_results(self):
        for args in ("0", "9 8", "-1", "1 10001", "1 2 3", "1.0"):
            with self.assertRaises(ValueError):
                self.roll(args)
        self.world.send_packet.assert_not_called()
        with self.assertRaises(ValueError):
            self.receive(101)
        with self.assertRaises(ValueError):
            party_packets.decode_random_roll(ByteReader(bytes(13)))
