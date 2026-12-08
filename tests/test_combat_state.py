import struct
import unittest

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
