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
