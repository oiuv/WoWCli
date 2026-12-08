import struct
import unittest
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import combat_state


class CombatObservationTests(unittest.TestCase):
    def test_power_and_cooldowns_follow_guid_and_signed_values(self):
        combat = combat_state.CombatState()
        # Target GUID 0x02 uses only byte zero.
        power = bytes([0x02]) + bytes([0, 0, 8, 3]) + struct.pack("<Bi", 3, -42)
        combat.handle(combat_state.POWER_UPDATE, ByteReader(power), lambda guid: guid == 2)
        self.assertEqual(combat.snapshot(2)["power_by_type"], {3: -42})

        bits = BitWriter()
        for value in (1, 0, 1, 0, 0, 0, 0):
            bits.bit(value)
        bits.bits(1, 21)
        bits.bits(0, 2)
        cooldown = bits.flush() + struct.pack("<II", 77, 60_000) + b"\x03"
        combat.handle(combat_state.SPELL_COOLDOWN, ByteReader(cooldown), lambda guid: guid == 2)
        self.assertEqual(combat.snapshot(2)["observed_cooldowns"][0]["spell_id"], 77)

        clear = b"\x14\x00\x03" + struct.pack("<I", 77)
        combat.handle(combat_state.CLEAR_COOLDOWN, ByteReader(clear), lambda guid: guid == 2)
        self.assertEqual(combat.snapshot(2)["observed_cooldowns"], [])

    def test_estimated_global_cooldown_uses_the_cast_start_and_expires(self):
        combat = combat_state.CombatState()
        catalog = Mock()
        catalog.spell_global_recovery.return_value = (133, 1000)
        cast = {"spell_id": 105361, "cast_sequence": 1, "flags": 2}

        with patch.object(combat_state.time, "monotonic", side_effect=[10.0, 10.25, 11.0]):
            combat.observe_cast_start(7, cast, catalog)
            combat.observe_cast_start(7, dict(cast, cast_sequence=0), catalog)
            active = combat.snapshot(7)
            expired = combat.snapshot(7)

        catalog.spell_global_recovery.assert_called_once_with(105361)
        self.assertEqual(active["estimated_global_cooldowns"],
                         [{"spell_id": 105361, "category": 133, "remaining_ms": 750}])
        self.assertEqual(active["observed_cooldowns"], [])
        self.assertEqual(expired["estimated_global_cooldowns"], [])

    def test_aura_baseline_add_remove_and_forget(self):
        combat = combat_state.CombatState()

        def packet(full, added):
            bits = BitWriter()
            bits.bit(0)
            bits.bit(full)
            bits.bits(1, 24)
            bits.bits(0b0001000, 7)
            bits.bit(added)
            if added:
                bits.bits(0, 22)
                bits.bit(0)
                bits.bits(0, 22)
                bits.bits(3, 2)
                payload = struct.pack("<BHIIIBIB", 1, 3, 55, 60000, 20000, 2, 1, 5)
            else:
                payload = b"\x05"
            return ByteReader(bits.flush() + payload + b"\x03")

        combat.handle(combat_state.AURA_UPDATE, packet(True, True), lambda guid: guid == 2)
        current = combat.snapshot(2)
        self.assertTrue(current["aura_baseline_received"])
        self.assertEqual(current["auras"][0]["spell_id"], 55)
        self.assertEqual(current["auras"][0]["stacks_or_charges"], 2)
        combat.handle(combat_state.AURA_UPDATE, packet(False, False), lambda guid: guid == 2)
        self.assertEqual(combat.snapshot(2)["auras"], [])
        combat.forget(2)
        self.assertFalse(combat.snapshot(2)["aura_baseline_received"])
