from types import SimpleNamespace
import unittest

from wowcli.gameplay.pets import health_funnel


class HealthFunnelTests(unittest.TestCase):
    def test_observation_matches_the_current_pet_and_the_warlocks_self_damage(self):
        def event(sequence, source, target, spell, kind, amount):
            return {"sequence": sequence, "source_guid": source, "target_guid": target, "spell_id": spell,
                    "type": kind, "effective_amount": amount, "overheal": 0, "absorbed": 0}

        events = [
            event(1, "4", "8", 755, "heal", 50),
            event(2, "9", "8", 755, "heal", 70),
            event(3, "4", "7", 755, "heal", 100),
            event(4, "4", "8", 755, "heal", 350),
            event(5, "4", "4", 755, "damage", 120),
            event(6, "9", "4", 755, "damage", 200),
            event(7, "4", "4", 689, "damage", 99),
        ]
        play = SimpleNamespace(combat=SimpleNamespace(auras={}), _wait=lambda sample, wait, step: sample())
        world = SimpleNamespace(char_guid=4, play=play, combat_log=SimpleNamespace(sequence=7, events=events))
        observed = health_funnel._observation(world, SimpleNamespace(guid=8), 755, None, False,
                                               1, None, 2, lambda: None)
        self.assertEqual(observed["heals"], [events[3]])
        self.assertEqual(observed["effective_amount"], 350)
        self.assertEqual(observed["health_cost_events"], [events[4]])
        self.assertEqual(observed["health_spent"], 120)
