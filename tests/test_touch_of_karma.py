from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import touch_of_karma


class TouchOfKarmaTests(unittest.TestCase):
    def test_preview_applies_glyph_range_and_keeps_unknown_glyph_state(self):
        self.assertEqual(touch_of_karma._range(23, 3, 95, False)["status"], "too_far")
        self.assertEqual(touch_of_karma._range(23, 3, 95, True)["status"], "in_range")
        self.assertEqual(touch_of_karma._range(23, 3, 95, None)["status"], "glyph_unconfirmed")
        self.assertEqual(touch_of_karma._range(25, 3, 95, True)["status"], "too_far")

    def test_watch_credits_only_fresh_periodic_karma_damage_to_the_marked_enemy(self):
        def row(sequence, source, target, spell=124280, method="periodic", amount=50, absorbed=0):
            return {"sequence": sequence, "type": "damage", "source_guid": source, "target_guid": target,
                    "spell_id": spell, "method": method, "amount": amount, "absorbed": absorbed}

        events = [row(1, "4", "8"), row(2, "10", "8"), row(3, "4", "9"), row(4, "4", "8", method="spell"),
                  row(5, "4", "8", spell=589), row(6, "4", "8"), row(7, "8", "4", spell=133, absorbed=300)]
        play = SimpleNamespace(combat=SimpleNamespace(auras={}), _wait=lambda sample, seconds, step: sample())
        world = SimpleNamespace(play=play, combat_log=SimpleNamespace(sequence=7, events=events))
        shield = (0, 1, {})
        with patch.object(touch_of_karma.auras, "active_self_aura", return_value=shield):
            result = touch_of_karma._watch(world, 4, 8, shield, None, 1, 7, lambda: None)
        self.assertEqual(result["returned_ticks"], [events[5]])
        self.assertEqual(result["returned_damage"], 50)
        self.assertEqual(result["incoming_absorbs"], [events[6]])
