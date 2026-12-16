from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay.pets import mend_pet


class MendPetTests(unittest.TestCase):
    def test_watch_keeps_final_tick_and_filters_other_recipients_and_casters(self):
        def tick(sequence, source, target):
            return {"sequence": sequence, "type": "heal", "method": "periodic", "spell_id": 136,
                    "source_guid": source, "target_guid": target, "effective_amount": 500,
                    "overheal": 25, "absorbed": 0}

        first = tick(2, "4", "8")
        final = tick(4, "4", "8")
        log = SimpleNamespace(sequence=3, events=[tick(1, "4", "8"), first, tick(3, "10", "8")])

        def poll(sample, seconds, step):
            self.assertFalse(sample())
            log.sequence = 5
            log.events.extend((final, tick(5, "4", "9")))
            self.assertTrue(sample())

        play = SimpleNamespace(combat=SimpleNamespace(auras={}), _wait=poll)
        world = SimpleNamespace(char_guid=4, play=play, combat_log=log)
        with patch.object(mend_pet.time, "monotonic", side_effect=[10, 10.4]):
            outcome = mend_pet._watch(world, SimpleNamespace(guid=8), None, 1, 11, lambda: None)

        self.assertEqual(outcome["end_reason"], "aura_ended")
        self.assertEqual(outcome["heals"], [first, final])
        self.assertEqual(outcome["effective_amount"], 1000)
        self.assertEqual(outcome["overheal"], 50)

    def test_default_watch_waits_past_an_overheal_for_the_first_effective_heal(self):
        first = {"sequence": 1, "type": "heal", "method": "periodic", "spell_id": 136, "source_guid": "4",
                 "target_guid": "8", "effective_amount": 0, "overheal": 500, "absorbed": 0}
        later = dict(first, sequence=2, effective_amount=400, overheal=100)
        row = {"spell_id": 136, "caster_guid": "4", "remaining_ms": None}
        log = SimpleNamespace(sequence=1, events=[first])

        def poll(sample, seconds, step):
            self.assertFalse(sample())
            log.sequence = 2
            log.events.append(later)
            self.assertTrue(sample())

        play = SimpleNamespace(combat=SimpleNamespace(auras={8: {0: (1, row)}}), _wait=poll)
        world = SimpleNamespace(char_guid=4, play=play, combat_log=log)
        outcome = mend_pet._watch(world, SimpleNamespace(guid=8), (0, 1, row), 0, mend_pet.DEFAULT_OBSERVATION,
                                  lambda: None, first_heal=True)
        self.assertEqual(outcome["end_reason"], "healing_observed")
        self.assertEqual(outcome["heals"], [first, later])
