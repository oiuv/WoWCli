import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import movement_effects as effects
from wowcli.packet import ByteReader, guid_byte_seq, guid_mask_bits


def packet(opcode, guid, counter):
    _, _, masks, before, after = effects.UPDATES[opcode]
    return (guid_mask_bits(guid, masks) + guid_byte_seq(guid, before)
            + struct.pack("<I", counter) + guid_byte_seq(guid, after))


class MovementEffectTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.w.emit, self.w.send_packet = Mock(), Mock()
        self.w.char_guid, self.w.map_id = cli.player_guid(3), 0
        self.w.pos, self.w.orientation = (1., 2., 3.), 0.
        self.state = self.w.play.movement_effects

    def read(self, args=""):
        cli.run_verb(self.w, None, "movement-effects " + args, strict=True)
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def test_effects_change_independently_and_acknowledge_the_received_counter(self):
        self.assertIsNone(self.read()["hover"])
        self.state.observe_self({"mflags": 0x100})
        for count, (opcode, expected, ack, offset) in enumerate((
                (0x1F9A, 4, 0x10F2, 8), (0x1802, 20, 0x0858, 0), (0x0C60, 28, 0x08D0, 12),
                (0x086A, 24, 0x10F2, 8), (0x08E0, 16, 0x08D0, 12), (0x02D3, 0, 0x0858, 0)), 5):
            self.w.play.on_packet(opcode, packet(opcode, self.w.char_guid, count))
            self.state.acknowledge(self.w)
            self.assertEqual(self.state.flags, expected << 24)
            op, data = self.w.send_packet.call_args.args
            self.assertEqual((op, struct.unpack_from("<I", data, offset)[0]), (ack, count))
        self.assertEqual(self.w.send_packet.call_count, 6)
        recent = self.read("limit=2")["recent"]
        self.assertEqual([(r["effect"], r["enabled"]) for r in recent], [("slow_fall", False), ("hover", False)])
        self.assertFalse(self.read()["water_walking"])

    def test_only_acknowledge_self_after_loading(self):
        op = 0x1802
        self.w.play.on_packet(op, packet(op, cli.player_guid(4), 1))
        self.assertFalse(self.state.pending)
        self.w.play.pending_worldport = 1
        self.w.play.on_packet(op, packet(op, self.w.char_guid, 2))
        self.state.acknowledge(self.w)
        self.w.send_packet.assert_not_called()
        self.w.play.pending_worldport = None
        self.state.acknowledge(self.w)
        self.w.send_packet.assert_called_once()
        with self.assertRaises(ValueError):
            self.state.receive(self.w, op, ByteReader(packet(op, self.w.char_guid, 3) + b"x"))
        self.assertFalse(self.state.pending)

    def test_move_turn_and_stop_keep_personal_flags_off_vehicle(self):
        self.state.observe_self({"mflags": effects.SLOW_FALL | 0x100})
        with patch("wowcli.cli.build_movement_body", return_value=b"") as build:
            self.w.move_forward(self.w.pos, 0.)
            self.w.move_face(1.)
            self.w.move_stop()
            self.assertEqual([c.kwargs["movement_flags"] for c in build.call_args_list],
                             [effects.SLOW_FALL | 1, effects.SLOW_FALL, effects.SLOW_FALL])
            self.w.move_guid = 77
            self.w.move_stop()
            self.assertFalse(build.call_args.kwargs["movement_flags"] & effects.MASK)
        self.state.observe_self({})
        self.assertFalse(self.read()["slow_fall"])
