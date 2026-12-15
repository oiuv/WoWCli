import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli, session
from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay.casting import CastConfirmation, decode_spell_go, decode_spell_start


def spell_hit(source_byte=0, caster_byte=0, rune_data=b'', destination=None):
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
    bits.bit(not rune_data)  # no runes before
    bits.bits(1, 21)
    bits.bits(0b0100 | bool(caster_byte), 4)  # Cast source byte 1, no predicted heal type, target mask, caster byte 3
    bits.bits(0b101000, 6)
    bits.bits(0, 8)  # Empty reserved GUID
    bits.bits(0b111101 if rune_data else 0b110001, 6)  # six progress bytes or none
    bits.bits(2, 20)  # Unit target
    presence = 0b100100 if rune_data else 0b110100  # no runes after
    bits.bits(presence | (0b10 if destination is not None else 0), 6)
    bits.bits(1, 24)
    if destination is not None:
        bits.bits(0, 8)  # No transport
    bits.bit(0)  # Caster byte 4
    bits.bits(0b00000010, 8)  # Hit target byte 0
    bits.bit(bool(source_byte))  # Cast source byte 3

    body = bytes((9, 9)) + struct.pack("<I", 123)
    if destination is not None:
        x, y, z = destination
        body += struct.pack("<fff", z, y, x)
    body += struct.pack("<IBi", 0, 0, 12) + rune_data + bytes((6, 9))
    if source_byte:
        body += bytes((source_byte ^ 1,))
    body += struct.pack("<IB", 1234, 6)
    if caster_byte:
        body += bytes((caster_byte ^ 1,))
    return bits.flush() + body


class SpellEventTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.emit = Mock()
        self.world.char_guid = 7

    def observe(self, body):
        self.world.emit.reset_mock()
        with patch("wowcli.gameplay.casting.decode_spell_go", wraps=decode_spell_go) as decode:
            self.world.auto(cli.SMSG_SPELL_GO, body)
        decode.assert_called_once()
        fields, = [call.kwargs for call in self.world.emit.call_args_list if call.args == ("spell_go",)]
        self.assertEqual(fields["size"], len(body))
        self.assertEqual(self.world.events[-1], ("spell_go", fields["spell"]))
        return session.event_fields(fields)

    def test_unwatched_cast_has_the_actual_caster_source_and_hits(self):
        fields = self.observe(spell_hit(source_byte=0x5A, caster_byte=0x7B))
        self.assertEqual(fields["spell"], "1234")
        data = fields["data"]
        self.assertEqual(data["status"], "decoded")
        self.assertEqual(data["spell_id"], 1234)
        self.assertEqual(data["cast_source_guid"], str((0x5A << 24) | 7))
        self.assertEqual(data["caster_guid"], str((0x7B << 24) | 7))
        self.assertEqual(data["target_guid"], "8")
        self.assertEqual(data["hits"], ["8"])

    def test_runes_between_power_and_sequence_are_kept_for_the_actual_caster(self):
        self.world.play.char_class = 6
        raw = bytes((15, 255, 255, 255, 255, 30, 0, 47))
        self.observe(spell_hit(caster_byte=3, rune_data=raw))
        self.assertIsNone(self.world.play.runes.latest)
        row = self.observe(spell_hit(rune_data=raw))["data"]
        self.assertEqual((row["spell_id"], row["cast_sequence"]), (1234, 9))
        self.assertEqual(row["runes"], {"before_mask": 47, "after_mask": 15,
                                        "readiness": [255, 255, 255, 255, 30, 0]})
        self.assertEqual(self.world.play.runes.latest["after_mask"], 15)
        self.assertNotIn("runes", self.observe(spell_hit())["data"])

    def test_truncation_gives_no_guess_and_does_not_consume_the_pending_cast(self):
        self.world.casts.pending = (1234, 9)
        fields = self.observe(spell_hit()[:-4])
        self.assertEqual(fields["spell"], "?")
        self.assertEqual(fields["data"], {"status": "undecoded", "spell_id": None})
        self.assertIsNone(self.world.casts.result)
        data = self.observe(spell_hit())["data"]
        self.assertEqual(self.world.casts.result, dict(data, status="executed"))


class CastConfirmationTests(unittest.TestCase):
    def test_spell_start_reports_server_cast_time(self):
        bits = BitWriter()
        bits.bits(0, 24)
        bits.bits(0b01000, 5)
        bits.bits(0, 3 + 2 + 25 + 13 + 1 + 24 + 1 + 1 + 21 + 8)
        bits.bits(0b111010, 6)
        bits.bits(0b100, 3)
        bits.bits(0, 8)
        bits.bits(0b1011100, 7)
        bits.bits(0, 28)
        bits.bits(0b101100011, 9)
        payload = bits.flush() + struct.pack("<IIBBBI", 2100, 0x2, 9, 6, 6, 1234)
        self.assertEqual(
            decode_spell_start(ByteReader(payload)),
            {"caster_guid": "7", "target_guid": "0", "spell_id": 1234,
             "cast_sequence": 9, "flags": 2, "cast_time_ms": 2100},
        )

    def test_spell_go_identifies_caster_sequence_and_hit(self):
        event = decode_spell_go(ByteReader(spell_hit()))
        self.assertEqual(event["caster_guid"], "7")
        self.assertEqual(event["spell_id"], 1234)
        self.assertEqual(event["cast_sequence"], 9)
        self.assertEqual(event["hits"], ["8"])
        self.assertEqual(event["power_after"], {"type": 0, "current": 12})

    def test_spell_go_exposes_the_confirmed_ground_position(self):
        point = (1.5, 2.0, -3.0)
        event = decode_spell_go(ByteReader(spell_hit(destination=point)))
        self.assertEqual(event["destination"], {"xyz": point, "transport_guid": "0"})

    def test_spell_go_decodes_the_item_source_byte_separately_from_the_caster(self):
        event = decode_spell_go(ByteReader(spell_hit(source_byte=0x5A, caster_byte=0x7B)))
        self.assertEqual(event["cast_source_guid"], str((0x5A << 24) | 7))
        self.assertEqual(event["caster_guid"], str((0x7B << 24) | 7))

    def test_other_casters_and_other_sequences_do_not_complete_request(self):
        casts = CastConfirmation()
        casts.pending = (1234, 9)
        casts.receive_success(8, ByteReader(spell_hit()))
        casts.receive_failure(struct.pack("<IIB", 1234, 13, 10))
        self.assertIsNone(casts.result)
        casts.receive_success(7, ByteReader(spell_hit()))
        self.assertEqual(casts.result["status"], "executed")

    def test_ground_action_sends_position_with_the_cast_sequence(self):
        casts = CastConfirmation()
        combat = SimpleNamespace(blocking_cooldown=Mock(return_value=None))
        play = SimpleNamespace(combat=combat, _wait=lambda predicate, timeout: predicate())
        world = SimpleNamespace(char_guid=7, cast=Mock(), play=play, emit=Mock())
        casts.execute(world, ["119393", "at=1.5,2,-3", "timeout=1"])
        world.cast.assert_called_once_with(119393, None, dest=(1.5, 2, -3), sequence=2)
        with self.assertRaises(ValueError):
            casts.execute(world, ["119393", "at=1,2,nan"])
        world.cast.assert_called_once()

    def test_timeout_disposes_of_pending_cast(self):
        casts = CastConfirmation()
        play = SimpleNamespace(_wait=lambda predicate, timeout: predicate())
        world = SimpleNamespace(cast=Mock(), play=play)
        self.assertEqual(casts.run(world, 1234, None, 0.1)["status"], "timed_out")
        self.assertIsNone(casts.pending)
        world.cast.assert_called_once_with(1234, None, sequence=2)
