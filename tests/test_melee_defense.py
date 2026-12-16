import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import ally_defense, talents


class MeleeDefenseTests(unittest.TestCase):
    def test_evasion_glyph_changes_preview_duration(self):
        layout = talents.TalentLayout(0, (talents.TalentGroup(259, (), (397,)),))
        world = SimpleNamespace(play=SimpleNamespace(talent_layout=layout))
        with patch.object(ally_defense.auras, "active_self_aura", return_value=None):
            preview = ally_defense._melee_defense_preview(world, ally_defense.EVASION)
        self.assertEqual((preview["avoidance"], preview["expected_duration_ms"]), ("DODGE", 15000))

    def test_received_parry_and_damage_amounts_are_kept_separate(self):
        aura = {"effect_mask": 3, "effect_amounts": [100, -20]}
        result = ally_defense._melee_defense_amounts(aura, ally_defense.DIE_BY_THE_SWORD)
        self.assertEqual(result, {"observed_avoidance_bonus_pct": 100, "observed_damage_reduction_pct": 20})
