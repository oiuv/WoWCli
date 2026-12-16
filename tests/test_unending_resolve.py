import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import combat_state, unending_resolve


class UnendingResolveTests(unittest.TestCase):
    def test_passive_glyph_confirms_reduction_without_sending_an_active_spell(self):
        caster, player = 1, object()
        glyph = unending_resolve.ETERNAL_GLYPH_AURA
        aura = {"spell_id": glyph, "caster_guid": str(caster), "remaining_ms": None,
                "effect_mask": 3, "effect_amounts": [148688.0, -10.0]}
        play = SimpleNamespace(me=lambda: player, pending_worldport=None, talent_layout=None,
                               combat=SimpleNamespace(auras={caster: {0: (time.monotonic(), aura)}}))
        world = SimpleNamespace(play=play, map_id=0, char_guid=caster, casts=Mock())

        result = unending_resolve._run(world, False, False, 5, 0)

        self.assertEqual(result["status"], "passive")
        self.assertEqual(result["observed_damage_reduction_pct"], 10)
        self.assertFalse(result["interrupt_protection"])
        self.assertFalse(result["silence_protection"])
        self.assertFalse(result["request_sent"])
        world.casts.run.assert_not_called()

    def test_short_glyph_only_reduces_the_users_own_spell_estimate(self):
        caster, spell = 1, unending_resolve.SPELL
        combat = combat_state.CombatState()
        catalog = SimpleNamespace(spell_charge_category=lambda _: None, spell_recovery_ms=lambda _: 180_000,
                                  spell_category_recovery=lambda _: None, spell_cooldown_category=lambda _: None)
        cast = {"caster_guid": str(caster), "cast_source_guid": str(caster), "spell_id": spell,
                "cast_sequence": 1, "flags": 0}
        glyph = {"spell_id": unending_resolve.SHORT_GLYPH_AURA, "caster_guid": "2", "remaining_ms": None}
        combat.auras[caster] = {0: (time.monotonic(), glyph)}
        combat.observe_spell_cast(caster, cast, catalog)
        standard = combat.blocking_cooldown(caster, spell_id=spell, include_spell_estimates=True)

        combat.auras[caster] = {}
        layout = SimpleNamespace(active_group=0, groups=[SimpleNamespace(glyph_ids=[unending_resolve.SHORT_GLYPH])])
        combat.observe_spell_cast(caster, cast, catalog, talent_layout=layout)
        shorter = combat.blocking_cooldown(caster, spell_id=spell, include_spell_estimates=True)

        self.assertTrue(standard["estimated"])
        self.assertTrue(shorter["estimated"])
        self.assertGreater(standard["remaining_ms"], 179_000)
        self.assertGreater(shorter["remaining_ms"], 119_000)
        self.assertLessEqual(shorter["remaining_ms"], 120_000)
