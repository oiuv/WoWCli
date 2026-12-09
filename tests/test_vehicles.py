import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, PlayState, SPLINEFLAG_TRANSPORT_ENTER, SPLINEFLAG_TRANSPORT_EXIT
from wowcli.gameplay import casting, vehicles


GUID = 0xF130007068018012
SPELL = 60206


def bar_packet(guid, flags=0x800):
    data = guid.to_bytes(8, "little")
    bits = BitWriter()
    for index in (7, 4):
        bits.bit(bool(data[index]))
    bits.bits(0, 21)
    bits.bits(1, 22)
    bits.bit(bool(data[2]))
    bits.bits(1, 20)
    for index in (5, 3, 6, 0, 1):
        bits.bit(bool(data[index]))

    def seq(*indices):
        return bytes(data[i] ^ 1 for i in indices if data[i])

    return (bits.flush() + struct.pack("<10I", 0, SPELL | 9 << 24, *([0] * 8))
            + struct.pack("<IIHI", 0, SPELL, 0, 300)
            + seq(2) + struct.pack("<I", 1234) + seq(7, 0, 3) + bytes(4)
            + seq(1, 4, 6) + bytes(4) + seq(5) + struct.pack("<HH", 0, flags))


class VehicleTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(move_guid=None, emit=Mock(), client_catalog=SimpleNamespace(
            lookup=lambda kind, spell: {"name": "Ram"} if spell == SPELL else None))
        self.play = self.world.play = PlayState(self.world)

    def test_bar_identifies_owner_across_cooldown_and_spell_lists(self):
        bar = vehicles.decode_control_bar(ByteReader(bar_packet(GUID)))
        self.assertEqual((bar.owner, bar.buttons[1], bar.flags), (GUID, (SPELL, 9), 0x800))
        self.assertIsNone(vehicles.decode_control_bar(ByteReader(bytes(17))))
        with self.assertRaisesRegex(ValueError, "size"):
            vehicles.decode_control_bar(ByteReader(bar_packet(GUID)[:-1]))

    def test_only_matching_bar_is_exposed_and_exit_clears_seat_and_control(self):
        movement = {"flags": SPLINEFLAG_TRANSPORT_ENTER, "transport": GUID, "seat": 0, "pts": []}
        self.play._own_spline(movement)
        self.play.control_bar = vehicles.decode_control_bar(ByteReader(bar_packet(GUID + 1)))
        self.assertEqual(vehicles.snapshot(self.world)["status"], "passenger")
        self.assertFalse(vehicles.snapshot(self.world)["action_bar_received"])
        with self.assertRaisesRegex(ValueError, "has not arrived"):
            vehicles.resolve_spell(self.play, "2")
        self.play.control_bar = vehicles.decode_control_bar(ByteReader(bar_packet(GUID)))
        self.play.vehicle_control_guid = self.world.move_guid = GUID
        status = vehicles.snapshot(self.world)
        self.assertEqual((status["status"], status["seat"], status["can_drive"]), ("driver", 0, True))
        self.assertEqual(status["actions"], [{"slot": 2, "spell_id": SPELL, "name": "Ram"}])
        self.assertEqual(vehicles.resolve_spell(self.play, "2"), (SPELL, 2))
        self.play._own_spline(dict(movement, flags=SPLINEFLAG_TRANSPORT_EXIT))
        self.assertEqual(vehicles.snapshot(self.world)["status"], "off")
        self.assertIsNone(self.play.control_bar)
        self.assertIsNone(self.world.move_guid)

    def test_a_non_seated_transport_spline_is_not_a_vehicle(self):
        self.play._own_spline({"flags": 0, "transport": GUID, "seat": None, "pts": []})
        self.assertEqual(vehicles.snapshot(self.world)["status"], "off")

    def test_vehicle_cast_confirmation_checks_caster_and_pet_failure_layout(self):
        casts = casting.CastConfirmation()
        with casts.expect(spell=SPELL, caster_guid=GUID) as sequence:
            reply = {"spell_id": SPELL, "cast_sequence": sequence, "caster_guid": "1"}
            casts.match_success(1, reply)
            self.assertIsNone(casts.result)
            casts.match_success(1, dict(reply, caster_guid=str(GUID)))
            self.assertEqual(casts.result["status"], "executed")
        with casts.expect(spell=SPELL, caster_guid=GUID) as sequence:
            casts.receive_failure(struct.pack("<IIB", 13, SPELL, sequence), pet=True)
            self.assertEqual(casts.result, {"spell_id": SPELL, "cast_sequence": sequence, "status": "rejected",
                                            "reason": 13})
