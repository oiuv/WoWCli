from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import zen_meditation


class ZenMeditationTests(unittest.TestCase):
    def test_watch_keeps_damage_when_channel_ends_before_the_damage_packet(self):
        activity = SimpleNamespace(outcome=None)
        first = {"sequence": 11, "type": "damage", "target_guid": "4", "spell_id": 133, "amount": 155}
        last = {"sequence": 12, "type": "damage", "target_guid": "4", "method": "melee", "amount": 400}
        log = SimpleNamespace(sequence=11, events=[first])

        def sample_three_times(sample, seconds, step):
            self.assertFalse(sample())
            activity.outcome = "interrupted"
            self.assertFalse(sample())
            log.sequence += 1
            log.events.append(last)
            self.assertTrue(sample())

        world = SimpleNamespace(char_guid=4, combat_log=log, play=SimpleNamespace(_wait=sample_three_times))
        with (patch.object(zen_meditation, "_charges", side_effect=[5, 4, None, None]),
              patch.object(zen_meditation.time, "monotonic", side_effect=[10, 10, 10.4])):
            observed = zen_meditation._watch(world, activity, 10, 8, lambda: True)

        self.assertEqual(observed["end_reason"], "interrupted")
        self.assertEqual(observed["incoming_damage"], [first, last])
        self.assertEqual(observed["last_observed_redirect_charges"], 4)
        self.assertEqual(observed["redirect_charge_changes"], [{"before": 5, "after": 4}])
