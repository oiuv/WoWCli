from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import drain_life


class DrainLifeTests(unittest.TestCase):
    def test_watch_attributes_periodic_damage_healing_and_fury_to_the_current_channel(self):
        def row(number, kind, spell, target, source="4", method="spell"):
            return {"sequence": number, "type": kind, "source_guid": source, "target_guid": target, "method": method,
                    "spell_id": spell, "amount": 40, "effective_amount": 35, "overheal": 5, "absorbed": 0,
                    "power_type": 15}

        damage = row(4, "damage", 89420, "8", method="periodic")
        heal = row(6, "heal", 89653, "4")
        fury = row(8, "energize", 104314, "4")
        log = SimpleNamespace(sequence=8, events=[row(1, "heal", 89653, "4"), row(2, "damage", 89420, "9"),
                              row(3, "damage", 689, "8", method="periodic"), damage,
                              row(5, "heal", 89653, "4", source="9"), heal, row(7, "energize", 100, "4"), fury])
        activity = SimpleNamespace(outcome="ended")

        def poll(sample, wait, step):
            self.assertFalse(sample())
            self.assertTrue(sample())

        world = SimpleNamespace(play=SimpleNamespace(_wait=poll), combat_log=log, char_guid=4)
        with patch.object(drain_life.time, "monotonic", side_effect=[10, 10.3]):
            observed = drain_life._watch(world, "8", 89420, activity, 1, 7, lambda: True)

        self.assertEqual(observed["damage"], [damage])
        self.assertEqual(observed["heals"], [heal])
        self.assertEqual(observed["fury_events"], [fury])
        self.assertEqual(observed["effective_damage"], 35)
        self.assertEqual(observed["healing"]["effective_amount"], 35)
        self.assertEqual(observed["demonic_fury_generated"], 40)
