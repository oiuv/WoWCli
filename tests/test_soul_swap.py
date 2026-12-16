import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import soul_swap as swap


class SoulSwapTests(unittest.TestCase):
    def test_shortened_existing_aura_counts_as_a_copy(self):
        old = (2, 100.0, {"remaining_ms": 12000})
        natural_update = (2, 100.5, {"remaining_ms": 11500, "stacks_or_charges": 5})
        shorter_copy = (2, 100.5, {"remaining_ms": 7000})
        self.assertFalse(swap._changed(old, natural_update))
        self.assertTrue(swap._changed(old, shorter_copy))

    def test_observing_a_new_hold_discards_the_previous_source(self):
        state = swap.SoulSwap()
        state.held = swap.HeldEffects((3, 10.0), 899001, {})
        world = SimpleNamespace()
        marker = (3, 11.0, {"remaining_ms": 3000})
        with patch.object(swap.auras, "active_self_aura", side_effect=(marker, None)):
            held, empowered = state._state(world)
        self.assertEqual(held, marker)
        self.assertIsNone(empowered)
        self.assertIsNone(state.held)
