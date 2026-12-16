import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import affliction_channels as channels


class AfflictionChannelTests(unittest.TestCase):
    def test_separates_channel_execute_and_death_shard_receipts(self):
        caster, guid = "10", "20"
        target = SimpleNamespace(guid=20, health=0, max_health=100, alive=lambda: False)
        play = Mock(objs={20: target})
        activity = SimpleNamespace(spell_id=channels.DRAIN_SOUL, outcome=None)
        damage = {"source_guid": caster, "target_guid": guid, "type": "damage", "method": "periodic",
                  "spell_id": channels.DRAIN_SOUL, "effective_amount": 7, "overkill": 0}
        shard = {"source_guid": caster, "target_guid": caster, "type": "energize",
                 "spell_id": channels.CHANNEL_SHARD, "power_type": 7, "amount": 100}
        events = [
            dict(damage, sequence=1),
            dict(damage, sequence=3),
            dict(damage, sequence=4, spell_id=980),
            dict(damage, sequence=5, spell_id=131737, method="spell", effective_amount=16),
            dict(damage, sequence=6, spell_id=131737, target_guid="21", method="spell"),
            dict(shard, sequence=7),
            dict(shard, sequence=8, spell_id=channels.DEATH_SHARDS, amount=300),
            dict(shard, sequence=9, spell_id=channels.DEATH_SHARDS, target_guid="19"),
        ]
        log = SimpleNamespace(events=events, sequence=9)

        def wait(predicate, seconds, step):
            self.assertFalse(predicate())
            activity.outcome = "ended"
            self.assertFalse(predicate())

        play._wait.side_effect = wait
        world = SimpleNamespace(play=play, combat_log=log, char_guid=10)
        result = channels._watch(world, target, activity, 2, 12, lambda: True)
        self.assertEqual(result["effective_channel_damage"], 7)
        self.assertEqual(result["effective_triggered_damage"], 16)
        self.assertEqual(result["reported_shard_units"], 400)
        self.assertEqual(result["reported_death_shard_units"], 300)
        self.assertEqual(result["target_state"], "dead")
        self.assertEqual(result["end_reason"], "ended")

    def test_execute_preflight_uses_the_observed_health_threshold(self):
        self.assertFalse(channels._vitals(SimpleNamespace(health=20, max_health=100), True)["below_execute_threshold"])
        self.assertTrue(channels._vitals(SimpleNamespace(health=19, max_health=100), True)["below_execute_threshold"])

    def test_malefic_grasp_observes_only_its_channel_and_the_casters_triggered_hits(self):
        target = SimpleNamespace(guid=20, health=100, max_health=100, alive=lambda: True)
        play = Mock(objs={20: target})
        play._wait.side_effect = lambda predicate, seconds, step: predicate()
        activity = SimpleNamespace(spell_id=channels.MALEFIC_GRASP, outcome=None)
        hit = {"source_guid": "10", "target_guid": "20", "type": "damage", "method": "periodic",
               "spell_id": channels.MALEFIC_GRASP, "effective_amount": 7, "overkill": 0}
        events = [
            dict(hit, sequence=1),
            dict(hit, sequence=2, spell_id=channels.DRAIN_SOUL),
            dict(hit, sequence=3, spell_id=146739),
            dict(hit, sequence=4, spell_id=131740, method="spell", effective_amount=16),
            dict(hit, sequence=5, spell_id=131740, method="spell", source_guid="11"),
            {"sequence": 6, "source_guid": "10", "target_guid": "10", "type": "energize",
             "spell_id": channels.CHANNEL_SHARD, "power_type": 7, "amount": 100},
        ]
        log = SimpleNamespace(events=events, sequence=6)
        world = SimpleNamespace(play=play, combat_log=log, char_guid=10)
        result = channels._watch(world, target, activity, 0, 6, lambda: True)
        self.assertEqual(result["damage_ticks"], [events[0]])
        self.assertEqual(result["triggered_damage"], [events[3]])
        self.assertNotIn("shard_events", result)
        self.assertNotIn("below_execute_threshold", result["target_after"])

    def test_eligible_dots_exclude_other_casters_and_expired_auras(self):
        stamp = time.monotonic()
        slots = {
            1: (stamp, {"spell_id": 980, "caster_guid": "10", "remaining_ms": 60000}),
            2: (stamp, {"spell_id": 146739, "caster_guid": "11", "remaining_ms": 60000}),
            3: (stamp, {"spell_id": 30108, "caster_guid": "10", "remaining_ms": 0}),
        }

        active = channels._owned_dots(slots, 10)

        self.assertEqual([(aura["spell_id"], aura["triggered_spell_id"]) for aura in active], [(980, 131737)])
