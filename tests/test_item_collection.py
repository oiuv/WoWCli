import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli, session
from wowcli.gameplay import item_collection, loot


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
        def take(wait, *, collection):
            self.assertEqual(collection, loot.CollectionLoot(11583))
            self.count += 2
            return 1

        self.world.loot_state.windows = {7: {"source_guid": 8}}
        self.world.loot_all = Mock(side_effect=take)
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
        self.assertEqual(self.world.play.kill_loop.call_args.kwargs["collection"], loot.CollectionLoot(11583))
        self.assertEqual(self.result()["loot_policy"], "all")
        self.assertEqual(self.result()["source_kind"], "unit")
        self.assertEqual(self.result()["count_delta"], 1)

    def active_window(self, reject):
        world = self.world
        window = {"loot_guid": 7, "source_guid": 8, "money_copper": 0, "removed": set(),
                  "items": [{"entry": item, "slot": slot, "count": 1, "available": True}
                            for slot, item in enumerate((36, 11583))]}
        world.loot_state.windows = {7: window}
        world.loot_release = Mock(side_effect=lambda guid: world.loot_state.windows.clear())
        world.play.inventory.side_effect = lambda: [(255, 23, 66, 11583, self.count)]
        world.play._wait.side_effect = lambda condition, wait: condition()
        sent = []

        def store(opcode, packet):
            self.assertEqual(opcode, loot.packets.STORE)
            slot = packet[-1]
            self.assertEqual(packet, loot.packets.take_packet(cli.BitWriter, [(7, slot)]))
            sent.append(slot)
            if slot in reject:
                world.inventory_failure = (reject[slot], (0, 0))
            elif slot == 1:
                window["removed"].add(slot)
                self.count += 1

        world.send_packet = store
        return sent

    def test_object_rejection_stops_with_details_and_allows_retry(self):
        sent = self.active_window({1: 50})
        self.world.play.used_go[8] = 1.
        with self.assertRaises(session.GameplayStopped):
            self.invoke(go="171938", count="3")
        self.assertEqual(sent, [1])
        result = self.result()
        self.assertEqual((result["status"], result["reason"], result["remaining"]), ("stopped", "inventory_full", 2))
        rejected = result["rejected_drop"]
        self.assertEqual((rejected["entry"], rejected["inventory_error"], rejected["source_guid"]), (11583, 50, "8"))
        self.assertNotIn(8, self.world.play.used_go)
        self.world.loot_release.assert_called_once_with(8)

    def test_requested_stack_before_incidental_drop_and_its_rejection_does_not_stop_collection(self):
        sent = self.active_window({0: 50})
        self.invoke(go="171938", count="2")
        self.assertEqual(sent, [1, 0])
        self.assertEqual(self.result()["status"], "reached")
        self.assertIsNone(self.result()["rejected_drop"])

    def last_loot(self):
        call, = [c for c in self.world.emit.call_args_list if c.args == ("loot_all_result",)]
        return json.loads(call.kwargs["data"])

    def test_target_only_skips_incidental_object_drop_before_sending(self):
        sent = self.active_window({})
        self.invoke(go="171938", count="2", loot="target")
        self.assertEqual(sent, [1])
        self.assertEqual(self.result()["loot_policy"], "target")
        result = self.last_loot()
        self.assertEqual(result["collection_entry"], 11583)
        self.assertEqual(result["skipped_items"], [
            {"entry": 36, "slot": 0, "count": 1, "source_guid": "8", "loot_guid": "7"}])
        self.world.loot_release.assert_called_once_with(8)

    def test_target_only_skips_an_entire_creature_window_but_keeps_money(self):
        sent = self.active_window({})
        self.world.loot_state.windows[7]["items"][1]["available"] = False
        self.world.play.kill_loop.side_effect = lambda *a, **kw: self.world.loot_all(
            3., collection=kw["collection"])
        money = {"status": "taken", "received_copper": 3}
        with patch.object(loot, "_money", return_value=money), self.assertRaises(session.GameplayStopped):
            self.invoke(**{"from": "3101", "count": "2", "loot": "target"})
        self.assertFalse(sent)
        row = self.last_loot()
        self.assertEqual(row["money"], money)
        self.assertEqual(row["items"], [])
        self.assertEqual([v["entry"] for v in row["skipped_items"]], [36])
        self.assertEqual(self.result()["remaining"], 1)
        self.world.loot_release.assert_called_once_with(8)

    def test_invalid_loot_choice_stops_before_hunting_or_already_met_goal(self):
        for count in ("1", "3"):
            with self.assertRaisesRegex(ValueError, "all or target"):
                self.invoke(**{"from": "3101", "count": count, "loot": "anything"})
        self.world.play.kill_loop.assert_not_called()

    def test_creature_with_item_limit_reports_partial_total(self):
        sent = self.active_window({1: 17})
        self.world.play.kill_loop.side_effect = lambda *a, **kw: self.world.loot_all(
            3., collection=kw["collection"])
        with self.assertRaises(session.GameplayStopped):
            self.invoke(**{"from": "3098", "count": "4"})
        self.assertEqual(sent, [1])
        row = self.result()
        self.assertEqual((row["reason"], row["source_kind"], row["count"]), ("item_limit", "unit", 1))

    def test_ordinary_loot_remains_batched_and_unavailable_slots_are_skipped(self):
        self.active_window({})
        with patch.object(loot, "_take", return_value=([], None)) as take:
            self.world.loot_all()
            self.assertEqual([item["entry"] for _, item in take.call_args.args[2]], [36, 11583])
            take.assert_called_once()
        self.active_window({})
        self.world.loot_state.windows[7]["items"][1]["available"] = False
        with patch.object(loot, "_take", return_value=([], None)) as take:
            self.world.loot_all(collection=loot.CollectionLoot(11583))
            self.assertEqual([item["entry"] for _, item in take.call_args.args[2]], [36])

    def test_rejects_ambiguous_sources_and_invalid_goals_before_interaction(self):
        for options in ({}, {"go": "1", "from": "2"}, {"go": "-1"}, {"go": "2", "timeout": "nan"},
                        {"go": "2", "count": "0"}, {"go": "2", "count": "2", "usewait": "inf"}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.invoke(**options)
        self.world.play.goto_object.assert_not_called()
