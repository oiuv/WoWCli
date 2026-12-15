import unittest

from wowcli.gameplay.ally_defense import _divine_reduction


class DivineProtectionTests(unittest.TestCase):
    def test_ordinary_and_glyphed_reductions_follow_the_aura_effects(self):
        self.assertEqual(_divine_reduction({"effect_amounts": [-40, 0], "effect_mask": 3}),
                         {"magic": 40, "physical": 0})
        self.assertEqual(_divine_reduction({"effect_amounts": [-20, -20], "effect_mask": 3}),
                         {"magic": 20, "physical": 20})
        self.assertEqual(_divine_reduction({"effect_amounts": [-40], "effect_mask": 1}),
                         {"magic": 40, "physical": None})
