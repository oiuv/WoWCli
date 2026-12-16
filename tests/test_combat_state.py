import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import combat_state


class CombatObservationTests(unittest.TestCase):
    def test_category_modifiers_use_fresh_signed_replies_and_optional_spell_data(self):
        world = Mock()
        world.play.combat = combat = combat_state.CombatState()
        world.client_catalog.spell_cooldown_category.return_value = 1176

        def invoke(suffix):
            run_verb(world, None, "cooldown-modifiers" + suffix, strict=True)
            self.assertEqual(world.emit.call_args.args, ("cooldown_modifiers",))
            return json.loads(world.emit.call_args.kwargs["data"])

        def receive(data):
            combat.handle(0x01DB, ByteReader(data), lambda _: True)

        packet = bytes.fromhex("00 00 10") + struct.pack("<iIiI", 900000, 1176, -1500, 42)
        world.send_packet.side_effect = lambda *_: receive(packet)
        result = invoke("")
        world.send_packet.assert_called_once_with(0x1203)
        self.assertEqual(result["modifiers"], [{"category_id": 42, "adjustment_ms": 1500},
                                                {"category_id": 1176, "adjustment_ms": -900000}])
        self.assertEqual(invoke(" category=44")["modifiers"], [])
        world.client_catalog.spell_cooldown_category.assert_not_called()
        self.assertEqual(invoke(" spell=8690")["modifiers"], result["modifiers"][1:])
        world.send_packet.side_effect = lambda *_: receive(bytes(3))
        self.assertEqual(invoke("")["modifiers"], [])
        world.send_packet.side_effect = None
        self.assertEqual(invoke("")["status"], "unconfirmed")
        self.assertIsNone(invoke("")["modifiers"])
        world.send_packet.reset_mock()
        world.client_catalog.spell_cooldown_category.return_value = None
        for invalid in (" spell=0", " category=-2", " 123", " category=3 spell=5", " spell=1"):
            with self.assertRaises(ValueError):
                invoke(invalid)
        world.send_packet.assert_not_called()
        for broken in (packet[:-1], packet + b"!", packet[:-4] + struct.pack("<I", 1176)):
            with self.assertRaises(ValueError):
                receive(broken)
        self.assertIsNone(combat.category_modifiers)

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

    def test_login_history_preserves_item_category_and_infinite_hold(self):
        bits = BitWriter()
        bits.bits(2, 19)
        bits.bits(0, 2)
        payload = bits.flush() + struct.pack("<10I", 60_000, 6948, 45_000, 1176, 8690, 0x80000000, 0, 1, 10, 88)
        combat = combat_state.CombatState()
        with patch.object(combat_state.time, "monotonic", return_value=30.0):
            combat.receive_history(2, ByteReader(payload))
        with patch.object(combat_state.time, "monotonic", return_value=40.0):
            item = combat.blocking_cooldown(2, item_id=6948)
            hold = combat.blocking_cooldown(2, spell_id=88)
            self.assertEqual((item["spell_id"], item["spell_remaining_ms"], item["category_remaining_ms"]),
                             (8690, 35000, 50000))
            self.assertTrue(hold["on_hold"])
            self.assertIsNone(hold["remaining_ms"])
            self.assertFalse(combat.cooldown_snapshot(3)["history_received"])
            # The event for spell 88 starts the real cooldown but carries no duration.
            event = struct.pack("<BIB", 0x04, 88, 3)
            combat.handle(combat_state.COOLDOWN_EVENT, ByteReader(event), lambda guid: guid == 2)
            self.assertIsNone(combat.blocking_cooldown(2, spell_id=88))

    def test_server_modifier_reduces_spell_and_item_category_deadlines(self):
        combat = combat_state.CombatState()
        payload = b"\x00\x00\x20" + struct.pack("<5I", 60000, 6948, 50000, 1176, 8690)
        with patch.object(combat_state.time, "monotonic", return_value=30.0):
            combat.receive_history(2, ByteReader(payload))
        with patch.object(combat_state.time, "monotonic", return_value=40.0):
            modifier = struct.pack("<BiBI", 0x20, -5000, 3, 8690)
            combat.handle(combat_state.MODIFY_COOLDOWN, ByteReader(modifier), lambda guid: guid == 2)
            row = combat.cooldown_snapshot(2)["observed"][0]
            self.assertEqual((row["remaining_ms"], row["spell_remaining_ms"], row["category_remaining_ms"]),
                             (45000, 35000, 45000))
            clear = b"\x14\x00\x03" + struct.pack("<I", 8690)
            combat.handle(combat_state.CLEAR_COOLDOWN, ByteReader(clear), lambda guid: guid == 2)
            self.assertEqual(combat.cooldown_snapshot(2)["observed"], [])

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

    def test_global_timer_is_filtered_by_target_spell_category_and_never_blocks_manual_casts(self):
        combat = combat_state.CombatState()
        catalog = Mock()
        catalog.spell_global_category.side_effect = {35395: 133, 6673: 133, 78: None, 879: 124}.get
        combat.global_cooldowns[7] = {133: (20217, 100.5), 100: (4, 102.)}
        with patch.object(combat_state.time, "monotonic", return_value=100) as clock:
            def timers(spell):
                return combat.cooldown_snapshot(7, spell_id=spell, catalog=catalog)["estimated_global_cooldowns"]
            self.assertEqual(timers(35395), [{"spell_id": 20217, "category": 133, "remaining_ms": 500}])
            self.assertEqual(timers(78), [])
            self.assertEqual(timers(879), [])
            self.assertEqual(combat.cooldown_snapshot(7, item_id=42)["estimated_global_cooldowns"], [])
            self.assertIsNone(combat.blocking_cooldown(7, spell_id=35395, catalog=catalog))
            self.assertIsNone(combat.blocking_cooldown(8, spell_id=35395, catalog=catalog, include_spell_estimates=True))
            clock.return_value = 100.5
            self.assertEqual(timers(6673), [])
            catalog.spell_global_category.side_effect = FileNotFoundError
            self.assertEqual(timers(35395), [])

    def test_taunt_estimate_uses_only_the_active_vigilance_caster_effect(self):
        combat = combat_state.CombatState()
        catalog = Mock()
        catalog.spell_charge_category.return_value = None
        catalog.spell_recovery_ms.return_value = None
        catalog.spell_category_recovery.return_value = (82, 8000)
        cast = {"caster_guid": "7", "cast_source_guid": "7", "cast_sequence": 1, "flags": 0,
                "spell_id": 355}
        aura = {"spell_id": 114030, "caster_guid": "7", "remaining_ms": 12000, "effect_mask": 2}
        with patch.object(combat_state.time, "monotonic", return_value=20.0) as clock:
            combat.auras[7] = {1: (20.0, aura)}
            combat.observe_spell_cast(7, cast, catalog)
            self.assertEqual(combat.cooldown_snapshot(7, spell_id=355)["estimated_spells"], [])
            for inactive in (dict(aura, effect_mask=1), dict(aura, caster_guid="8")):
                combat.auras[7][1] = (20.0, inactive)
                combat.observe_spell_cast(7, cast, catalog)
                self.assertEqual(combat.cooldown_snapshot(7, spell_id=355)["estimated_spells"][0]["remaining_ms"], 8000)
            combat.auras[7][1] = (20.0, aura)
            clock.return_value = 32.0
            combat.observe_spell_cast(7, cast, catalog)
            self.assertEqual(combat.cooldown_snapshot(7, spell_id=355)["estimated_spells"][0]["remaining_ms"], 8000)

    def test_dark_soul_has_a_personal_cooldown_even_with_a_charge_category(self):
        catalog = Mock()
        catalog.spell_charge_category.return_value = 1447
        catalog.spell_recovery_ms.return_value = 120_000
        catalog.spell_category_recovery.return_value = None
        cast = {"caster_guid": "7", "cast_source_guid": "7", "cast_sequence": 1,
                "flags": 0, "spell_id": 113858}
        talent = {"spell_id": 108505, "caster_guid": "7", "remaining_ms": None}

        with patch.object(combat_state.time, "monotonic", return_value=30.0):
            for active_talent, duration in ((False, 120_000), (True, 20_000)):
                with self.subTest(active_talent=active_talent):
                    combat = combat_state.CombatState()
                    if active_talent:
                        combat.auras[7] = {1: (30.0, talent)}
                    combat.observe_spell_cast(7, cast, catalog)
                    state = combat.cooldown_snapshot(7, spell_id=113858)
                    self.assertEqual(state["estimated_spells"][0]["remaining_ms"], duration)

            combat.observe_spell_cast(7, dict(cast, spell_id=2139), catalog)
            self.assertEqual(combat.cooldown_snapshot(7, spell_id=2139)["estimated_spells"], [])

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
