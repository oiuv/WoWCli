import unittest

from wowcli.gameplay import chaos_bolt


class ChaosBoltTests(unittest.TestCase):
    def test_backdraft_requires_its_chaos_bolt_effect_and_three_charges(self):
        aura = {"effect_mask": 7, "stacks_or_charges": 3}

        self.assertTrue(chaos_bolt._can_use_backdraft(aura))
        self.assertFalse(chaos_bolt._can_use_backdraft(dict(aura, effect_mask=3)))
        self.assertFalse(chaos_bolt._can_use_backdraft(dict(aura, stacks_or_charges=2)))
        self.assertFalse(chaos_bolt._can_use_backdraft(None))
