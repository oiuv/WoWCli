import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import raid_debuffs
from wowcli.gameplay.combat_state import CombatState


def armor(caster, stacks, duration=30000):
    return {"spell_id": 113746, "caster_guid": str(caster), "remaining_ms": duration,
            "stacks_or_charges": stacks}


class RaidDebuffTests(unittest.TestCase):
    def test_partial_aura_list_preserves_unknown_and_uses_highest_observed_stack(self):
        combat = CombatState()
        now = time.monotonic()
        combat.auras[20] = {1: (now, armor(31, 1)), 2: (now, armor(32, 2))}
        fields, baseline = raid_debuffs._coverage(SimpleNamespace(combat=combat), 20)
        self.assertFalse(baseline)
        self.assertEqual(fields["weakened_armor"]["stacks"], 2)
        self.assertEqual(fields["magic_vulnerability"]["status"], "unknown")
        combat.complete_auras.add(20)
        fields, baseline = raid_debuffs._coverage(SimpleNamespace(combat=combat), 20)
        self.assertTrue(baseline)
        self.assertEqual(fields["magic_vulnerability"]["status"], "missing")

    def test_cast_confirms_own_stack_and_reports_other_players_coverage(self):
        target = SimpleNamespace(entry=94, kind="unit", alive=lambda: True, attackable=lambda: True)
        for caster in (30, 31):
            with self.subTest(caster=caster):
                combat = CombatState()
                combat.blocking_cooldown = Mock(return_value=None)
                combat.auras[20] = {1: (time.monotonic(), armor(caster, 1))}
                play = SimpleNamespace(me=lambda: SimpleNamespace(u64=lambda field: 20), combat=combat,
                                       spellbook_seen=True, known_spells={7386}, objs={20: target},
                                       is_dead=lambda: False, on_taxi=lambda: False, pending_worldport=None)

                def wait(predicate, timeout, step):
                    self.assertFalse(predicate())
                    combat.auras[20][1] = time.monotonic() + 0.1, armor(caster, 2)
                    predicate()

                play._wait = wait
                cast = Mock(return_value={"status": "executed", "hits": ["20"]})
                world = SimpleNamespace(play=play, char_guid=30, map_id=0, _mguid=lambda: 30,
                                        casts=SimpleNamespace(run=cast), client_catalog=SimpleNamespace())
                with patch.object(raid_debuffs, "_range", return_value={}):
                    result = raid_debuffs._run(world, None, 7386, False, 5, 1)
                cast.assert_called_once_with(world, 7386, 20, 5, check_cooldown=True)
                self.assertEqual(result["coverage"]["weakened_armor"]["stacks"], 2)
                if caster == 30:
                    self.assertEqual(result["status"], "stacked")
                    self.assertEqual(result["applied_aura"]["caster_guid"], "30")
                else:
                    self.assertEqual(result["status"], "coverage_unchanged")
                    self.assertNotIn("applied_aura", result)

    def test_miss_reports_the_exact_target_reason_without_waiting(self):
        target = SimpleNamespace(entry=94, kind="unit", alive=lambda: True, attackable=lambda: True)
        combat = CombatState()
        combat.blocking_cooldown = Mock(return_value=None)
        combat.auras[20] = {1: (time.monotonic(), armor(31, 2))}
        play = SimpleNamespace(me=lambda: SimpleNamespace(u64=lambda field: 20), combat=combat,
                               spellbook_seen=True, known_spells={7386}, objs={20: target},
                               is_dead=lambda: False, on_taxi=lambda: False, pending_worldport=None, _wait=Mock())
        miss = {"guid": "20", "reason": 4, "reason_name": "PARRY"}
        cast = Mock(return_value={"status": "executed", "hits": [], "misses": [miss]})
        world = SimpleNamespace(play=play, char_guid=30, map_id=0, _mguid=lambda: 30,
                                casts=SimpleNamespace(run=cast), client_catalog=SimpleNamespace())
        with patch.object(raid_debuffs, "_range", return_value={}):
            result = raid_debuffs._run(world, None, 7386, False, 5, 1)
        self.assertEqual(result["status"], "target_not_hit")
        self.assertEqual(result["target_miss"], miss)
        self.assertEqual(result["coverage"]["weakened_armor"]["stacks"], 2)
        play._wait.assert_not_called()
