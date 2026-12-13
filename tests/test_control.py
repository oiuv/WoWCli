import json
import struct
import time
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import control
from wowcli.packet import BitWriter, ByteReader, guid_byte_seq


def aura_body(*effects):
    bits = BitWriter()
    bits.bits(len(effects), 22)
    body = bytearray()
    for kind, mechanic, index, slot in effects:
        bits.bits(kind, 8)
        bits.bits(mechanic, 8)
        body.extend((index, slot))
    return bits.flush() + body


class ControlTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid = cli.player_guid(3)
        w.emit, w.send_packet = Mock(), Mock()
        self.slots = w.play.combat.auras[w.char_guid] = {}

    def read(self, args=""):
        cli.run_verb(self.world, None, "control-state " + args, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_effects_follow_the_aura_and_never_the_next_occupant(self):
        stun = {"flags": 16, "spell_id": 853, "caster_guid": "4", "effect_mask": 3,
                "remaining_ms": 0, "max_duration_ms": 6000}
        self.slots[5] = (time.monotonic(), stun.copy())
        effect = (12, 12, 0, 5)
        body = aura_body(effect, effect, (8, 9, 1, 5), (7, 7, 2, 5), (7, 7, 0, 8))
        self.world.play.on_packet(control.AURA, body)
        self.world.play.on_packet(control.AURA, body)
        state = self.read("limit=1")
        self.assertEqual(state["status"], "observed")
        self.assertEqual(len(state["recent"]), 1)
        self.assertEqual([r["spell_id"] for r in state["recent"][0]["effects"]], [853, 853, None, None])
        row, = state["auras"]
        self.assertEqual(row["remaining_ms"], 0)
        self.assertEqual([r["type"] for r in row["control_effects"]], ["stun", "silence"])
        self.slots[5] = (time.monotonic(), dict(stun, flags=2, spell_id=999))
        self.world.play.on_packet(control.AURA, aura_body(effect))
        self.assertEqual(self.read()["status"], "not_observed")
        self.assertEqual(self.read("limit=0")["recent"], [])
        self.world.send_packet.assert_not_called()

    def test_direct_notices_preserve_distinct_guid_roles_and_durations(self):
        guid = 0x0807060504030201
        bits = BitWriter()
        for value, count in ((1, 1), (26, 8), (63, 6), (11, 8), (1, 1)):
            bits.bits(value, count)
        body = struct.pack("<4I", 6552, 2, 4000, 5000) + bits.flush()
        self.world.play.on_packet(control.ADD, body + guid_byte_seq(guid, (4, 2, 5, 6, 0, 7, 1, 3)))
        bits = BitWriter()
        bits.bits(31, 5)
        bits.bits(12, 8)
        bits.bits(7, 3)
        body = bits.flush() + guid_byte_seq(guid, (1, 0, 3, 6, 2, 4)) + struct.pack("<I", 1)
        self.world.play.on_packet(control.REMOVE, body + guid_byte_seq(guid, (5, 7)))
        add, remove = self.read()["recent"]
        self.assertEqual((add["caster_guid"], add["spell_id"], add["type"]), (str(guid), 6552, "interrupt"))
        self.assertEqual((add["base_duration_ms"], add["max_duration_ms"]), (4000, 5000))
        self.assertEqual((remove["target_guid"], remove["mechanic"], remove["damage_class"]), (str(guid), "stun", 1))
        self.assertNotIn("spell_id", remove)

    def test_reject_malformed_before_recording(self):
        for body in (aura_body(), aura_body((1, 1, 32, 2)), aura_body((1, 1, 0, 1)) + b"x"):
            with self.assertRaises(ValueError):
                self.world.play.control.receive(self.world, control.AURA, ByteReader(body))
        self.assertEqual(self.read()["recent"], [])
        with self.assertRaises(ValueError):
            self.read("limit=51")
