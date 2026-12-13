import json
import struct
import time
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import control
from wowcli.packet import BitWriter, ByteReader, guid_byte_seq, packed_guid


def aura_body(*effects):
    bits = BitWriter()
    bits.bits(len(effects), 22)
    body = bytearray()
    for kind, mechanic, index, slot in effects:
        bits.bits(kind, 8)
        bits.bits(mechanic, 8)
        body.extend((index, slot))
    return bits.flush() + body


def permission(guid, allow):
    bits = BitWriter()
    for index in (2, 7, None, 0, 3, 6, 5, 1, 4):
        bits.bit(allow if index is None else (guid >> (8 * index)) & 0xFF)
    return bits.flush() + guid_byte_seq(guid, (1, 5, 7, 4, 2, 6, 3, 0))


def mover(guid):
    return packed_guid(guid, (5, 1, 4, 2, 3, 7, 0, 6), (4, 6, 2, 0, 3, 7, 5, 1))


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

    def test_login_and_control_loss_require_a_fresh_mover_after_the_grant(self):
        w = self.world
        guid = w.char_guid
        self.assertEqual(self.read()["movement"]["status"], "not_observed")
        w.play.on_packet(control.ACTIVE_MOVER, mover(guid))
        self.assertIsNone(self.read()["movement"]["allow_move"])
        self.assertEqual(self.read("wait-mover=1")["wait_mover"], "active")
        w.play.on_packet(control.CLIENT_CONTROL, permission(guid, False))
        row = self.read()
        self.assertEqual(row["movement"]["status"], "revoked")
        self.assertFalse(row["movement"]["allow_move"])
        self.assertIsNone(row["movement"]["active_guid"])
        self.assertEqual(row["recent"], [])
        self.assertEqual(row["status"], "not_observed")
        w.play._wait = lambda condition, timeout: condition()
        self.assertEqual(self.read("wait-mover=1")["wait_mover"], "timed_out")

        def restore(condition, timeout):
            self.assertEqual(timeout, 4)
            w.play.on_packet(control.CLIENT_CONTROL, permission(guid, True))
            self.assertEqual(w.play.control.movement.snapshot(w)["status"], "pending")
            self.assertFalse(condition())
            w.play.on_packet(control.ACTIVE_MOVER, mover(guid))
            return condition()

        w.play._wait = restore
        row = self.read("wait-mover=4 limit=0")
        self.assertEqual(row["wait_mover"], "active")
        self.assertEqual(row["movement"]["active_guid"], str(guid))
        self.assertTrue(row["movement"]["allow_move"])
        w.send_packet.assert_not_called()

    def test_vehicle_duplicate_and_late_revoke_do_not_erase_the_new_driver(self):
        w = self.world
        vehicle = 0x0807060504030201
        w.play.on_packet(control.CLIENT_CONTROL, permission(vehicle, True))
        self.assertEqual(w.move_guid, vehicle)
        w.play.on_packet(control.ACTIVE_MOVER, mover(vehicle))
        w.emit.reset_mock()
        w.play.on_packet(control.ACTIVE_MOVER, mover(vehicle))
        w.emit.assert_not_called()
        self.assertEqual(self.read()["movement"]["status"], "active")
        w.move_guid = w.char_guid
        self.assertEqual(self.read()["movement"]["status"], "mismatch")
        self.assertEqual(w.move_guid, w.char_guid)
        w.move_guid = vehicle

        def exit_vehicle(condition, timeout):
            w.play.on_packet(control.CLIENT_CONTROL, permission(w.char_guid, True))
            w.play.on_packet(control.ACTIVE_MOVER, mover(w.char_guid))
            w.play.on_packet(control.CLIENT_CONTROL, permission(vehicle, False))
            return condition()

        w.play._wait = exit_vehicle
        row = self.read("wait-mover=4")
        self.assertEqual(row["wait_mover"], "mover_changed")
        self.assertEqual(row["movement"]["active_guid"], str(w.char_guid))
        self.assertEqual(row["movement"]["status"], "active")
        self.assertFalse(w.play.vehicle)
        self.assertEqual(w.play.errors, {})

    def test_invalid_mover_packets_and_wait_options_do_not_change_control(self):
        w = self.world
        for body in (mover(0), mover(100) + b"x"):
            with self.assertRaises(ValueError):
                w.play.control.receive(w, control.ACTIVE_MOVER, ByteReader(body))
        for body in (permission(0, True), permission(100, False) + b"x"):
            with self.assertRaises(ValueError):
                control.decode_control(ByteReader(body))
        for value in ("0", "nan", "inf", "-1", "2 wait-mover=1", "1 extra"):
            with self.assertRaises(ValueError):
                self.read("wait-mover=" + value)
        self.assertEqual(self.read()["movement"]["status"], "not_observed")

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
