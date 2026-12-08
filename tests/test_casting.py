import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay.casting import CastConfirmation, decode_spell_go


def spell_hit():
    # Caster GUID 7 launches spell 1234, sequence 9, at target GUID 8.
    bits = BitWriter()
    for mask in (0, 1, 0, 0, 0, 1, 0):
        bits.bit(mask)
    bits.bits(0, 20 + 25 + 24)
    bits.bits(0b01, 2)
    bits.bits(0, 13)
    bits.bits(0b0001, 4)
    bits.bits(0, 9)  # Empty item GUID and cast source byte 7
    bits.bits(0b10000000, 8)  # Target byte 0
    bits.bit(1)  # no runes before
    bits.bits(1, 21)
    bits.bits(0b0100, 4)  # Cast source byte 1, no predicted heal type, target mask, caster byte 3
    bits.bits(0b101000, 6)
    bits.bits(0, 8)  # Empty reserved GUID
    bits.bits(0b110001, 6)
    bits.bits(2, 20)  # Unit target
    bits.bits(0b110100, 6)
    bits.bits(1, 24)
    bits.bit(0)  # Caster byte 4
    bits.bits(0b00000010, 8)  # Hit target byte 0
    bits.bit(0)  # Cast source byte 3

    body = bytes((9, 9)) + struct.pack("<IIBiBBIB", 123, 0, 0, 12, 6, 9, 1234, 6)
    return bits.flush() + body


class CastConfirmationTests(unittest.TestCase):
    def test_spell_go_identifies_caster_sequence_and_hit(self):
        event = decode_spell_go(ByteReader(spell_hit()))
        self.assertEqual(event["caster_guid"], "7")
        self.assertEqual(event["spell_id"], 1234)
        self.assertEqual(event["cast_sequence"], 9)
        self.assertEqual(event["hits"], ["8"])
        self.assertEqual(event["power_after"], {"type": 0, "current": 12})

    def test_other_casters_and_other_sequences_do_not_complete_request(self):
        casts = CastConfirmation()
        casts.pending = (1234, 9)
        casts.receive_success(8, ByteReader(spell_hit()))
        casts.receive_failure(struct.pack("<IIB", 1234, 13, 10))
        self.assertIsNone(casts.result)
        casts.receive_success(7, ByteReader(spell_hit()))
        self.assertEqual(casts.result["status"], "executed")

    def test_timeout_disposes_of_pending_cast(self):
        casts = CastConfirmation()
        play = SimpleNamespace(_wait=lambda predicate, timeout: predicate())
        world = SimpleNamespace(cast=Mock(), play=play)
        self.assertEqual(casts.run(world, 1234, None, 0.1)["status"], "timed_out")
        self.assertIsNone(casts.pending)
        world.cast.assert_called_once_with(1234, None, sequence=2)
