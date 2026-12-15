import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import vampiric_blood


class VampiricBloodTests(unittest.TestCase):
    def test_observes_only_heals_to_the_caster_during_the_aura(self):
        unit = SimpleNamespace(guid=17, health=100, max_health=115)
        aura = {"spell_id": vampiric_blood.SPELL, "caster_guid": "17", "effect_mask": 3,
                "effect_amounts": [25.0, 15.0], "remaining_ms": 10000}
        applied = (3, 198.0, aura)
        combat = SimpleNamespace(auras={17: {3: (198.0, aura)}})
        events = [
            {"sequence": 1, "time_ms": 7990, "type": "heal", "target_guid": "17"},
            {"sequence": 2, "time_ms": 8200, "type": "heal", "target_guid": "18"},
            {"sequence": 3, "time_ms": 8300, "type": "heal", "target_guid": "17"},
        ]

        def wait(ready, timeout, step):
            if not ready():
                combat.auras[17].clear()
                unit.max_health = 100
                self.assertTrue(ready())

        world = SimpleNamespace(play=SimpleNamespace(combat=combat, _wait=wait),
                                combat_log=SimpleNamespace(started=190.0, sequence=3, events=events))
        with patch.object(vampiric_blood.time, "monotonic", return_value=200.0):
            result = vampiric_blood.observe(world, unit, applied, {"current": 85, "maximum": 100},
                                            205.0, 12.0, lambda: None)
        self.assertEqual(result["observed_maximum_delta"], 15)
        self.assertEqual(result["healing_received_pct"], 25)
        self.assertEqual(result["healing"], [events[2]])
        self.assertEqual(result["observation_end"], "aura_ended")
        self.assertEqual(result["health_after"]["maximum"], 100)
