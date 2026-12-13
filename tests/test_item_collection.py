import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli, session
from wowcli.gameplay import item_collection


class ItemCollectionTests(unittest.TestCase):
    def setUp(self):
        self.world = world = cli.WorldClient.__new__(cli.WorldClient)
        world.emit = Mock()
        world._action_deadline = None
        world.map_id, world.pos = 1, (1., 2., 3.)
        world.play = play = Mock()
        self.count = 1
        play.item_count.side_effect = lambda _: self.count
        play.is_dead.return_value = False
        play.attackers.return_value = []
        play.used_go = {}
        play.goto_object.return_value = SimpleNamespace(guid=8)
        play.stuck.side_effect = lambda verb, args, reason, quest: self.stop(verb, reason, quest)
        world.loot_state = SimpleNamespace(pending_windows=0, windows={})

    def stop(self, verb, reason, quest):
        raise session.GameplayStopped(verb, reason, self.world.map_id, self.world.pos, quest)

    def invoke(self, **options):
        args = ["11583"] + [f"{key}={value}" for key, value in options.items()]
        item_collection.execute(self.world, args, ["11583"], options, 30., 25136, None)

    def result(self):
        self.assertEqual(self.world.emit.call_args.args, ("collect_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_deadline_covers_search_recovery_and_opening_and_is_released_after_timeout(self):
        for stage in ("goto_object", "use_gameobject", "corpse_run", "_ensure_hunter_pet"):
            with self.subTest(stage=stage):
                world = self.world
                world.play.is_dead.return_value = stage == "corpse_run"
                clock = [0.]

                def block(*args, **kwargs):
                    self.assertEqual(world._action_deadline, .4)
                    clock[0] += .4
                    world.check_action_budget()

                with patch.object(world.play, stage, side_effect=block), patch.object(
                        cli.time, "monotonic", side_effect=lambda: clock[0]):
                    with self.assertRaises(session.GameplayStopped):
                        self.invoke(go="171938", count="2", timeout=".4", wait="4")
                    self.assertIsNone(world._action_deadline)
                    world.check_action_budget()
                row = self.result()
                self.assertEqual((row["status"], row["count"], row["remaining"]), ("timed_out", 1, 1))
        self.assertEqual(self.world.play.stop_automatic_combat.call_count, 4)

    def test_result_counts_stacks_and_skips_actions_for_an_already_met_goal(self):
        def loot(wait):
            self.count += 2
            return 1

        self.world.loot_state.windows = {7: {"source_guid": 8}}
        self.world.loot_all = Mock(side_effect=loot)
        self.invoke(go="171938", count="2")
        result = self.result()
        self.assertEqual((result["initial_count"], result["count"], result["count_delta"],
                          result["requested_count"], result["remaining"]), (1, 3, 2, 2, 0))
        self.invoke(go="171938", count="3")
        self.assertEqual(self.result()["count_delta"], 0)
        self.world.play.goto_object.assert_called_once()
        self.world.loot_all.assert_called_once()

    def test_mismatched_windows_stop_collection_and_do_not_take_another_sources_loot(self):
        self.world.loot_state.windows = {8: {"source_guid": 9}}
        self.world.loot_all = Mock()
        with self.assertRaises(session.GameplayStopped):
            self.invoke(go="171938", count="2")
        self.world.loot_all.assert_not_called()
        self.assertEqual(self.result()["reason"], "other_source guid=8")

    def test_creature_collection_keeps_the_combat_deadline_and_source(self):
        self.world.play.kill_loop.side_effect = lambda *args, **kwargs: setattr(self, "count", 2)
        self.invoke(**{"from": "3098", "timeout": "3", "count": "2"})
        self.assertEqual(self.world.play.kill_loop.call_args.args[5], 3.)
        self.assertEqual(self.result()["source_kind"], "unit")
        self.assertEqual(self.result()["count_delta"], 1)

    def test_rejects_ambiguous_sources_and_invalid_goals_before_interaction(self):
        for options in ({}, {"go": "1", "from": "2"}, {"go": "-1"}, {"go": "2", "timeout": "nan"},
                        {"go": "2", "count": "0"}, {"go": "2", "count": "2", "usewait": "inf"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.invoke(**options)
        self.world.play.goto_object.assert_not_called()
