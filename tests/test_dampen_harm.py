from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import dampen_harm


class DampenHarmTests(unittest.TestCase):
    def test_preview_uses_the_reported_max_health_field(self):
        self.assertEqual(dampen_harm.preview(SimpleNamespace(max_health=6011))["threshold_damage"], 1202)
        self.assertIsNone(dampen_harm.preview(SimpleNamespace(max_health=0))["threshold_damage"])

    def test_final_absorbed_hit_is_kept_when_the_aura_vanishes(self):
        guid = 4
        initial = (0, 101.0, {"stacks_or_charges": 2})
        later = (0, 102.0, {"stacks_or_charges": 1})
        early = {"sequence": 81, "time_ms": 950, "type": "damage", "target_guid": "4", "absorbed": 700}
        log = SimpleNamespace(started=100.0, sequence=81, events=[early])

        def sample_twice(check, timeout, step):
            self.assertFalse(check())
            for target in ("7", "4"):
                log.sequence += 1
                log.events.append({"sequence": log.sequence, "time_ms": 2100, "type": "damage",
                                   "target_guid": target, "absorbed": 700})
            self.assertTrue(check())

        world = SimpleNamespace(char_guid=guid, combat_log=log, play=SimpleNamespace(_wait=sample_twice))
        with (patch.object(dampen_harm.auras, "active_self_aura", side_effect=[later, None]),
              patch.object(dampen_harm.auras, "observed_change", return_value=None)):
            observed = dampen_harm.observe(world, initial, 80, 10, lambda: None)

        self.assertEqual(observed["end_reason"], "aura_ended")
        self.assertEqual(observed["charge_changes"], [{"before": 2, "after": 1}])
        self.assertEqual(observed["charges_remaining"], 0)
        self.assertEqual(observed["incoming_damage"], [early, log.events[-1]])
