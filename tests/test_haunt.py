import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import haunt


class HauntTests(unittest.TestCase):
    def setUp(self):
        self.caster = SimpleNamespace(fields={51: 300}, combat_reach=1.0)
        self.target = Mock(entry=21, kind="unit", combat_reach=1.0)
        self.target.position.return_value = (12.0, 0.0, 0.0)
        self.auras = {}
        self.play = SimpleNamespace(
            me=lambda: self.caster, objs={20: self.target}, cast_control=SimpleNamespace(active=None),
            known_spells={haunt.SPELL}, spellbook_seen=True, pending_worldport=None, is_dead=lambda: False,
            on_taxi=lambda: False, combat=SimpleNamespace(auras=self.auras, blocking_cooldown=Mock(return_value=None)),
            _wait=Mock(),
        )
        self.cast = Mock(return_value={"status": "executed", "hits": ["20"],
                                       "power_after": {"type": haunt.SHARD_POWER, "current": 200}})
        self.log = SimpleNamespace(sequence=1, events=[])
        self.world = SimpleNamespace(
            play=self.play, char_guid=10, map_id=0, pos=(0.0, 0.0, 0.0), _mguid=lambda: 10,
            casts=SimpleNamespace(run=self.cast), combat_log=self.log, client_catalog=None,
            resolve_target=int,
        )
        reaction_patch = patch.object(haunt.reactions, "Reactions")
        self.addCleanup(reaction_patch.stop)
        reaction_patch.start().return_value.describe.return_value = {"from_you": {"reaction": "hostile"}}

    def test_preview_with_less_than_one_shard_does_not_cast(self):
        self.caster.fields[51] = 99

        result = haunt._run(self.world, "20", True, 6, 50, ())

        self.assertEqual(result["status"], "insufficient_shards")
        self.assertEqual(result["expected_shard_cost"], 100)
        self.assertFalse(result["request_sent"])
        self.cast.assert_not_called()

    def test_cast_waits_for_own_impact_and_aura(self):
        hit = {"sequence": 2, "type": "damage", "method": "spell", "spell_id": haunt.SPELL,
               "source_guid": "10", "target_guid": "20", "overkill": 0}

        def wait(predicate, timeout, step):
            self.log.events.append(dict(hit, source_guid="11"))
            self.auras[20] = {1: (0, {"spell_id": haunt.SPELL, "caster_guid": "11", "remaining_ms": None})}
            self.assertFalse(predicate())
            self.log.events.append(hit)
            self.caster.fields[51] = 200
            self.assertFalse(predicate())
            self.auras[20][2] = (0, {"spell_id": haunt.SPELL, "caster_guid": "10", "remaining_ms": None})
            self.assertTrue(predicate())

        self.play._wait.side_effect = wait

        result = haunt._run(self.world, "20", False, 6, 50, ())

        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["direct_damage"], hit)
        self.assertEqual(result["aura_after"]["caster_guid"], "10")
        self.assertEqual(result["shard_units_after_cast"], 200)
        self.assertEqual(result["shard_units_observed"], 200)
