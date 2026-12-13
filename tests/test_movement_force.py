import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import movement_force


# Dark Winds, on the first bridge in Throne of Thunder, build 18414.
START = bytes.fromhex("1a0056ccc74512ffe74207000000df1500109a99b9400006000000007a4db045")
END = bytes.fromhex("14060015000000df150010")


class MovementForceTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w = self.w
        w.char_guid, w.map_id, w.pos = cli.player_guid(1), 1098, (5646.78, 6263.64, 116)
        w.emit, w.send_packet = Mock(), Mock()
        w.play._wait = lambda check, timeout: check()

    def query(self, args=""):
        cli.run_verb(self.w, None, "movement-force " + args, strict=True)
        self.assertEqual(self.w.emit.call_args.args, ("movement_force",))
        self.w.send_packet.assert_not_called()
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def test_real_force_and_removal_do_not_move_the_character(self):
        w = self.w
        before = w.pos
        self.assertEqual(self.query()["status"], "not_observed")
        self.assertEqual(self.query("wait-gone=1")["status"], "timed_out")
        w.play._on_packet(0x1DBE, START)
        self.assertEqual(w.emit.call_args.args, ("movement_force_update",))
        current = self.query("wait=1")
        self.assertEqual(current["status"], "active")
        force = current["force"]
        self.assertEqual((force["type"], force["counter"], force["force_id"]), (1, 7, 268441055))
        self.assertAlmostEqual(force["strength"], 5.8, places=5)
        for value, expected in zip(force["source"], (5641.685, 6393.542, 115.998)):
            self.assertAlmostEqual(value, expected, delta=0.01)
        self.assertEqual(self.query("wait-gone=1")["status"], "timed_out")
        w.play._on_packet(0x0341, END[:-4] + bytes(4))
        self.assertEqual(self.query()["force"], force)
        w.play._wait = lambda check, timeout: w.play._on_packet(0x0341, END)
        result = self.query("wait-gone=1")
        self.assertEqual(result["status"], "removed")
        self.assertIsNone(result["force"])
        self.assertEqual(result["removal"], {"counter": 21, "force_id": force["force_id"]})
        self.assertEqual(w.pos, before)

    def test_other_movers_and_bad_payloads_cannot_replace_the_last_observation(self):
        self.w.char_guid = cli.player_guid(2)
        self.w.play._on_packet(0x1DBE, START)
        self.assertEqual(self.query()["status"], "not_observed")
        for body in (START + b"x", START[:-4] + struct.pack("<f", float("nan")), START[:-1]):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                movement_force.decode(0x1DBE, cli.ByteReader(body))
        with self.assertRaises(ValueError):
            movement_force.decode(0x0341, cli.ByteReader(END + b"x"))

    def test_transfer_clears_force_and_ends_a_wait(self):
        play = self.w.play
        play._on_packet(0x1DBE, START)
        transfer = struct.pack("<fIfff", 0, 1, 0, 0, 0)
        play._wait = lambda check, timeout: play._on_packet(cli.SMSG_NEW_WORLD, transfer)
        with patch.object(cli, "log"):
            self.assertEqual(self.query("wait-gone=2")["status"], "map_changed")
        self.assertEqual(self.query()["status"], "not_observed")

    def test_reject_invalid_wait(self):
        for args in ("wait=nan", "wait=-1", "wait=0", "wait-gone=inf", "wait=1 wait-gone=2", "go"):
            with self.assertRaises(ValueError):
                self.query(args)
