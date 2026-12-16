import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import shadowburn as burn


POWER, MAX_POWER = 100, 110


class ShadowburnTests(unittest.TestCase):
    def test_exact_execute_boundary_does_not_cast(self):
        caster = Mock(combat_reach=1.5)
        unit = Mock(entry=94, kind="unit", health=20, max_health=100)
        play = Mock(known_spells={burn.SPELL}, pending_worldport=None, objs={20: unit})
        play.me.return_value = caster
        play.is_dead.return_value = play.on_taxi.return_value = False
        play.cast_control.active = None
        world = SimpleNamespace(play=play, char_guid=10, map_id=0, _mguid=lambda: 10, casts=Mock())
        with (patch.object(burn.targeting, "resolve", return_value=20),
              patch.object(burn.reactions, "Reactions") as faction):
            faction.return_value.describe.return_value = {"from_you": {"reaction": "hostile"}}
            result = burn._run(world, "20", False, 8, (POWER, MAX_POWER), None)
        self.assertEqual(result["status"], "above_execute_threshold")
        self.assertFalse(result["request_sent"])
        world.casts.run.assert_not_called()

    def test_copied_kill_and_primary_mana_return_are_distinct_evidence(self):
        caster = SimpleNamespace(fields={POWER: 250, POWER + 3: 20, MAX_POWER: 300, MAX_POWER + 3: 40})
        primary = Mock(guid=20, alive=Mock(return_value=True))
        secondary = Mock(guid=30, alive=Mock(return_value=True))
        play = Mock(objs={20: primary, 30: secondary})
        play.me.return_value = caster
        play.combat.auras = {}
        damage = {"type": "damage", "method": "spell", "spell_id": burn.SPELL, "sequence": 5,
                  "source_guid": "10", "target_guid": "30", "overkill": 7}
        stale = {"type": "energize", "spell_id": burn.MANA_RETURN, "sequence": 4,
                 "source_guid": "10", "target_guid": "10", "power_type": 0, "amount": 45}
        events = [stale, damage]
        world = SimpleNamespace(play=play, char_guid=10, combat_log=SimpleNamespace(events=events))
        cast = {"power_after": {"type": 14, "current": 0}, "hits": ["10", "20", "30"]}

        def wait(check, timeout, step):
            self.assertFalse(check())
            events.append(dict(stale, sequence=6))
            self.assertFalse(check())

        play._wait.side_effect = wait
        result = burn._follow(world, primary, (POWER, MAX_POWER), {"max_ember_units": 40, "mana": 205},
                              cast, 4, 0, 8, lambda: True)
        self.assertEqual(result["status"], "mana_and_ember_gain_observed")
        self.assertEqual(result["target_state"], "alive")
        self.assertEqual(result["death_target_guids"], ["30"])
        self.assertEqual(result["mana_return"]["sequence"], 6)
        self.assertEqual(result["ember_units_gained_after_cost"], 20)

    def test_havoc_copy_can_resolve_when_the_primary_misses(self):
        caster = Mock(combat_reach=1.5, fields={POWER + 3: 10})
        target = Mock(kind="unit", entry=94, health=15, max_health=100, combat_reach=1.5)
        target.position.return_value = (8, 0, 0)
        play = Mock(known_spells={burn.SPELL}, pending_worldport=None, objs={20: target})
        play.me.return_value = caster
        play.is_dead.return_value = play.on_taxi.return_value = False
        play.cast_control.active = None
        world = SimpleNamespace(play=play, char_guid=10, map_id=0, _mguid=lambda: 10, pos=(0, 0, 0),
                                casts=Mock(), combat_log=SimpleNamespace(sequence=0))
        world.casts.run.return_value = {"status": "executed", "hits": ["10", "30"]}
        with (patch.object(burn.targeting, "resolve", return_value=20),
              patch.object(burn.reactions, "Reactions") as faction,
              patch.object(burn, "_follow", return_value={"status": "ember_gain_observed"}) as follow):
            faction.return_value.describe.return_value = {"from_you": {"reaction": "hostile"}}
            result = burn._run(world, "20", False, 8, (POWER, MAX_POWER), None)
        self.assertEqual(result["status"], "ember_gain_observed")
        self.assertFalse(result["primary_hit"])
        follow.assert_called_once()
