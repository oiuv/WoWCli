import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import runes
from wowcli.packet import BitWriter, ByteReader


def sync(progress, kinds=runes.BASE):
    bits = BitWriter()
    bits.bits(6, 23)
    return bits.flush() + b"".join(bytes(pair) for pair in zip(progress, kinds))


class RuneTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid = cli.player_guid(44)
        w.play.char_class = 6
        w.emit, w.send_packet = Mock(), Mock()
        me = w.play.objs[w.char_guid] = cli.TrackedObject(w.char_guid, 4)
        for i in range(4):
            me.fields[cli.UF_PLAYER_RUNE_REGEN + i] = struct.unpack("<I", struct.pack("<f", .1))[0]
        self.runes = w.play.runes

    def query(self, line="runes"):
        cli.run_verb(self.w, None, line, strict=True)
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def test_class_and_unknown_progress(self):
        self.assertEqual(self.query()["status"], "not_observed")
        self.assertIsNone(self.query()["slots"][0]["reported_ready"])
        self.w.play.char_class = 1
        self.w.auto(runes.CONVERT, bytes([3, 5]))
        self.assertEqual(self.query(), {"status": "not_applicable", "slots": [], "recent": []})
        self.w.send_packet.assert_not_called()

    @patch("wowcli.gameplay.runes.time.monotonic")
    def test_depleted_pairs_recharge_in_order_and_do_not_rewrite_reports(self, clock):
        clock.return_value = 42
        self.w.auto(runes.RESYNC, sync([0, 51, 255, 255, 0, 0]))
        clock.return_value = 43.5
        view = self.query("combat-state")["runes"]
        self.assertEqual(view["last_report"]["after_mask"], 12)
        self.assertEqual([row["estimated_remaining_ms"] for row in view["slots"]],
                         [16500, 6500, 0, 0, None, None])
        clock.return_value = 53
        second = self.query()["slots"][1]
        self.assertEqual(second["estimated_remaining_ms"], 0)
        self.assertFalse(second["reported_ready"])
        self.assertEqual(second["readiness"], 51)

    def test_conversion_changes_slot_type_and_resync_supplies_all_six(self):
        w = self.w
        w.auto(runes.CONVERT, bytes([3, 1]))
        converted = self.query()["slots"][1]
        self.assertEqual((converted["slot"], converted["type"], converted["base_type"]), (2, "death", "blood"))
        w.auto(runes.RESYNC, sync([255] * 6))
        state = self.query("runes limit=1")
        self.assertEqual([row["source"] for row in state["recent"]], ["resync"])
        self.assertEqual(state["slots"][1]["type"], "blood")
        self.assertTrue(all(row["reported_ready"] for row in state["slots"]))
        for opcode, invalid in ((runes.CONVERT, bytes([3, 6])), (runes.CONVERT, bytes([4, 0])),
                                (runes.RESYNC, sync([0] * 6, [3, 3, 3, 3, 3, 4]))):
            with self.assertRaises(ValueError):
                self.runes.receive(w, opcode, ByteReader(invalid))
        self.assertEqual(self.runes.types, list(runes.BASE))
        self.assertEqual(len(self.runes.history), 2)

    def test_tied_pair_and_missing_regen(self):
        report = {"after_mask": 60, "before_mask": 61, "readiness": [0, 0, 255, 255, 255, 255]}
        self.assertEqual(runes._delays(report, runes.BASE, [.1] * 4)[:2], [20000, 10000])
        self.assertEqual(runes._delays(report, runes.BASE, [None] * 4)[:2], [None, None])
        self.w.reset_character_state()
        self.assertIsNot(self.w.play.runes, self.runes)
