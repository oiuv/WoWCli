import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import combat_log, deterrence


class DeterrenceTests(unittest.TestCase):
    def test_aura_amounts_report_the_effective_reduction(self):
        data = {"remaining_ms": None, "effect_mask": 127,
                "effect_amounts": [-100, 100, 0, 0, -50, 0, 0]}
        self.assertEqual(deterrence._aura_report((0, 0, data))["observed_damage_reduction_pct"], 50)

    def test_wait_groups_incoming_results_from_the_active_aura_interval(self):
        aura = (0, 105.0, {"spell_id": 148467})
        events = [
            {"sequence": 1, "time_ms": 4900, "target_guid": "5", "type": "miss", "reason_name": "DEFLECT"},
            {"sequence": 2, "time_ms": 5000, "target_guid": "6", "type": "miss", "reason_name": "DEFLECT"},
            {"sequence": 3, "time_ms": 5100, "target_guid": "5", "type": "miss", "reason_name": "DEFLECT"},
            {"sequence": 4, "time_ms": 5101, "target_guid": "5", "type": "damage", "method": "melee",
             "amount": 0, "melee_outcome": "MISS"},
            {"sequence": 5, "time_ms": 5102, "target_guid": "5", "type": "damage", "method": "periodic",
             "amount": 17},
        ]
        world = SimpleNamespace(char_guid=5, play=Mock(),
                                combat_log=SimpleNamespace(started=100.0, sequence=5, events=events))

        def watch(cond, wait, step):
            self.assertFalse(cond())
            self.assertFalse(cond())

        world.play._wait.side_effect = watch
        with patch.object(deterrence, "_active", return_value=aura):
            result = deterrence._watch(world, aura, 0, 3.0, lambda: True)
        self.assertEqual(result["spells_deflected"], [events[2]])
        self.assertEqual(result["melee_avoided"], [events[3]])
        self.assertEqual(result["damage_taken"], [events[4]])

    def test_combat_log_keeps_deflections_from_spell_go(self):
        log, world = combat_log.CombatLog(), SimpleNamespace(char_guid=5, play=SimpleNamespace(objs={}),
                                                            client_catalog=Mock(), emit=Mock())
        world.client_catalog.lookup.return_value = {"name": "Fireball"}
        log.observe_cast_outcomes(world, {"caster_guid": "4", "spell_id": 133, "cast_sequence": 18,
                                         "server_time_ms": 220, "misses": [{"reason": 9, "guid": "5"}]})
        row = log.events[-1]
        self.assertEqual((row["type"], row["target_guid"], row["reason_name"]), ("miss", "5", "DEFLECT"))
