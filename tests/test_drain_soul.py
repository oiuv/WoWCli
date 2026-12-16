import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import drain_soul as drain


class DrainSoulTests(unittest.TestCase):
    def test_separates_channel_execute_and_death_shard_receipts(self):
        caster, guid = "10", "20"
        target = SimpleNamespace(guid=20, health=0, max_health=100, alive=lambda: False)
        play = Mock(objs={20: target})
        activity = SimpleNamespace(outcome=None)
        damage = {"source_guid": caster, "target_guid": guid, "type": "damage", "method": "periodic",
                  "spell_id": drain.SPELL, "effective_amount": 7, "overkill": 0}
        shard = {"source_guid": caster, "target_guid": caster, "type": "energize",
                 "spell_id": drain.CHANNEL_SHARD, "power_type": 7, "amount": 100}
        events = [
            dict(damage, sequence=1),
            dict(damage, sequence=3),
            dict(damage, sequence=4, spell_id=980),
            dict(damage, sequence=5, spell_id=131737, method="spell", effective_amount=16),
            dict(damage, sequence=6, spell_id=131737, target_guid="21", method="spell"),
            dict(shard, sequence=7),
            dict(shard, sequence=8, spell_id=drain.DEATH_SHARDS, amount=300),
            dict(shard, sequence=9, spell_id=drain.DEATH_SHARDS, target_guid="19"),
        ]
        log = SimpleNamespace(events=events, sequence=9)

        def wait(predicate, seconds, step):
            self.assertFalse(predicate())
            activity.outcome = "ended"
            self.assertFalse(predicate())

        play._wait.side_effect = wait
        world = SimpleNamespace(play=play, combat_log=log, char_guid=10)
        result = drain._watch(world, target, activity, 2, 12, lambda: True)
        self.assertEqual(result["effective_channel_damage"], 7)
        self.assertEqual(result["effective_triggered_damage"], 16)
        self.assertEqual(result["reported_shard_units"], 400)
        self.assertEqual(result["reported_death_shard_units"], 300)
        self.assertEqual(result["target_state"], "dead")
        self.assertEqual(result["end_reason"], "ended")

    def test_execute_preflight_uses_the_observed_health_threshold(self):
        self.assertFalse(drain._vitals(SimpleNamespace(health=20, max_health=100))["below_execute_threshold"])
        self.assertTrue(drain._vitals(SimpleNamespace(health=19, max_health=100))["below_execute_threshold"])
