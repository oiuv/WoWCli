import struct
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import spell_charges


ROLL, CATEGORY = 109132, 1365


def snapshot(*records):
    bits = BitWriter()
    bits.bits(len(records), 21)
    return ByteReader(bits.flush() + b"".join(struct.pack("<iBI", *row) for row in records))


class SpellChargesTests(unittest.TestCase):
    def setUp(self):
        catalog = SimpleNamespace(spell_charge_category=lambda spell: CATEGORY if spell == ROLL else None,
                                  charge_category=lambda category: (2, 20_000) if category == CATEGORY else None)
        self.state = spell_charges.SpellCharges(catalog)

    def test_successive_confirmed_uses_keep_the_first_recovery_deadline(self):
        cast = {"caster_guid": "2", "cast_sequence": 2, "spell_id": ROLL}
        with patch.object(spell_charges.time, "monotonic", return_value=10):
            self.state.receive(2, spell_charges.SEND_CHARGES, snapshot())
            self.assertEqual(self.state.snapshot(spell=ROLL)["charges"][0]["available"], 2)
            self.assertIsNone(self.state.observe_cast(2, dict(cast, caster_guid="3")))
            self.assertIsNone(self.state.observe_cast(2, dict(cast, cast_sequence=0)))
            self.assertEqual(self.state.observe_cast(2, cast), CATEGORY)
        with patch.object(spell_charges.time, "monotonic", return_value=12):
            self.state.observe_cast(2, dict(cast, cast_sequence=1))
            row = self.state.snapshot(spell=ROLL)["charges"][0]
            self.assertEqual((row["consumed"], row["available"], row["next_charge_remaining_ms"], row["source"]),
                             (2, 0, 18000, "estimated"))
        with patch.object(spell_charges.time, "monotonic", return_value=31):
            row = self.state.snapshot(spell=ROLL)["charges"][0]
            self.assertEqual((row["consumed"], row["available"], row["next_charge_remaining_ms"]), (1, 1, 19000))
        with patch.object(spell_charges.time, "monotonic", return_value=50):
            self.assertEqual(self.state.snapshot(spell=ROLL)["charges"][0]["available"], 2)
            self.assertEqual(self.state.snapshot()["charges"], [])

    def test_realm_snapshot_and_single_category_clear_without_extracted_tables(self):
        self.state.catalog.charge_category = lambda _: None
        with patch.object(spell_charges.time, "monotonic", return_value=20):
            self.state.receive(2, spell_charges.SEND_CHARGES, snapshot((6000, 2, CATEGORY)))
        with patch.object(spell_charges.time, "monotonic", return_value=22):
            row = self.state.snapshot(CATEGORY)["charges"][0]
            self.assertEqual((row["consumed"], row["next_charge_remaining_ms"], row["source"]), (2, 4000, "realm"))
            self.assertIsNone(row["available"])
            other_guid_clear = ByteReader(struct.pack("<BIB", 0x40, CATEGORY, 2))
            self.assertFalse(self.state.receive(2, spell_charges.CLEAR_CHARGES, other_guid_clear))
        with patch.object(spell_charges.time, "monotonic", return_value=29):
            self.assertIsNone(self.state.snapshot(CATEGORY)["charges"][0]["consumed"])
            confirmed_clear = ByteReader(struct.pack("<BIB", 0x40, CATEGORY, 3))
            self.assertTrue(self.state.receive(2, spell_charges.CLEAR_CHARGES, confirmed_clear))
            row = self.state.snapshot(CATEGORY)["charges"][0]
            self.assertEqual((row["consumed"], row["source"]), (0, "realm"))

    def test_full_clear_and_invalid_snapshot_leave_consistent_state(self):
        self.state.receive(2, spell_charges.SEND_CHARGES, snapshot((15000, 2, CATEGORY)))
        with self.assertRaisesRegex(ValueError, "invalid spell charge"):
            self.state.receive(2, spell_charges.SEND_CHARGES, snapshot((-1, 2, CATEGORY)))
        self.assertEqual(self.state.snapshot(CATEGORY)["charges"][0]["consumed"], 2)
        self.state.receive(2, spell_charges.CLEAR_ALL, ByteReader(b"\x80\x03"))
        self.assertEqual(self.state.snapshot(CATEGORY)["charges"][0]["consumed"], 0)
