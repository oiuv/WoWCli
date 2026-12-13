import json
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import combo_points as combo
from wowcli.packet import ByteReader, guid_byte_seq, guid_mask_bits


def update(target, points):
    return (guid_mask_bits(target, (0, 5, 6, 3, 7, 4, 1, 2))
            + guid_byte_seq(target, (5, 6, 4, 7, 3, 0)) + bytes([points])
            + guid_byte_seq(target, (2, 1)))


class ComboTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid = cli.player_guid(3)
        w.emit, w.send_packet = Mock(), Mock()
        self.target = 0xF130000ABC010102
        w.play.objs[self.target] = cli.TrackedObject(self.target, 3)

    def query(self, line="combo-points"):
        cli.run_verb(self.w, None, line, strict=True)
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def test_build_and_clear_do_not_depend_on_selection(self):
        self.assertIsNone(self.query()["points"])
        self.w.auto(combo.PLAYER, update(self.target, 2))
        state = self.query("combat-state")["combo_points"]
        self.assertEqual((state["target_guid"], state["points"]), (str(self.target), 2))
        self.w.auto(combo.PLAYER, update(self.target, 0))
        clear = self.query("combo-points limit=1")
        self.assertEqual(clear["status"], "cleared")
        self.assertIsNone(clear["target_guid"])
        self.assertEqual(clear["recent"][0]["target_guid"], str(self.target))
        self.w.send_packet.assert_not_called()

    def test_controlled_mover_and_target_are_separate(self):
        data = bytes.fromhex("ff ff 0f 0c 05 00 07 08 02 0b 11 0e 0a 03 06 04 04 09 0d")
        self.w.auto(combo.MOVER, data)
        self.assertEqual(self.query()["status"], "not_observed")
        self.w.play.vehicle_control_guid = self.w.move_guid = 0x0807060504030201
        view = self.query()
        self.assertEqual((view["source_guid"], view["target_guid"], view["points"]),
                         (str(self.w.move_guid), str(0x100F0E0D0C0B0A09), 4))
        self.assertEqual(view["recent"][0]["source"], "controlled")
        self.w.play._set_vehicle(False, "test")
        self.assertIsNone(self.w.play.combo_points.latest)

    def test_leave_view_and_malformed_packet(self):
        self.w.auto(combo.PLAYER, update(self.target, 5))
        self.w.play._forget(self.target)
        self.assertEqual(self.query()["status"], "not_observed")
        for body in (update(0, 5), update(self.target, 3) + b"x"):
            with self.assertRaises(ValueError):
                self.w.play.combo_points.receive(self.w, combo.PLAYER, ByteReader(body))
        self.assertEqual(len(self.query()["recent"]), 1)
