import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import npc_approach


class NpcApproachTests(unittest.TestCase):
    def setUp(self):
        self.world = cli.WorldClient.__new__(cli.WorldClient)
        vars(self.world).update(char_guid=1, pos=(0., 0., 1.), map_id=1, on_transport=False,
                                emit=Mock(), move_stop=Mock(), _action_deadline=None)
        self.play = self.world.play = cli.PlayState(self.world)
        self.world.conversation = cli.gossip.Conversation()
        self.npc = self.create(7, 32972, (83., 0., 1.))

    def create(self, guid, entry, point):
        npc = self.play.objs[guid] = cli.TrackedObject(guid, 3)
        npc.fields[cli.UF_ENTRY] = entry
        npc.pos = point
        return npc

    def lose_sight(self):
        self.play._update_object(struct.pack("<HIBIBB", 1, 1, 3, 1, 1, 7))

    def test_goto_by_guid_selects_farther_matching_spawn_even_with_zero_wait(self):
        far = self.create(9, 32972, (92., 0., 1.))

        def walk(goal, *args, **kwargs):
            self.assertEqual(goal(), far.pos)
            self.world.pos = (90., 0., 1.)
            return "ok"

        self.play.walk_to = Mock(side_effect=walk)
        cli.run_verb(self.world, None, "goto-npc 32972 guid=0x9 wait=0", strict=True)
        self.play.walk_to.assert_called_once()
        self.assertEqual(self.world.emit.call_args.args, ("goto_object_result",))
        row = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((row["guid"], row["requested_guid"], row["kind"]), ("9", "9", "unit"))
        self.assertEqual((row["distance"], row["range"], row["within_range"]), (2., 3., True))
        self.assertEqual(row["target_position"], [92., 0., 1.])

    def test_conversations_open_only_the_requested_source(self):
        world = self.world
        far = self.create(9, 32972, (92., 0., 1.))
        self.play.face = Mock()
        self.play.walk_to = Mock(return_value="ok")
        world.pump = Mock()
        world.conversation.text.resolve = Mock(return_value=None)

        def hello(guid):
            world.conversation.receive_menu(world, {"guid": guid, "menu": 1, "text": 0, "options": [], "quests": []})

        world.gossip_hello = Mock(side_effect=hello)
        world.gameobject_use = Mock(side_effect=hello)
        for verb in ("talk", "gossip-open"):
            for kind in (3, 5):
                far.typeid = kind
                opener = world.gameobject_use if kind == 5 else world.gossip_hello
                opener.reset_mock()
                line = f"{verb} 32972 guid=0x9 wait=0" + (" go=1" if kind == 5 else "")
                cli.run_verb(world, None, line, strict=True)
                opener.assert_called_once_with(9)
                self.assertEqual(world.gossip["guid"], 9)
                if verb == "gossip-open":
                    row = json.loads(world.emit.call_args.kwargs["data"])
                    self.assertEqual((row["requested_guid"], row["guid"], row["menu"]["guid"]), ("9", "9", "9"))

    def test_quest_list_at_a_board_requires_the_requested_guid(self):
        world = self.world
        world.quest_discovery = cli.quests.QuestDiscovery(Mock())
        self.play.quest_status = Mock(return_value="none")
        board = self.play.objs[21] = cli.TrackedObject(21, 5)
        board.fields[cli.UF_ENTRY] = 206111
        board.pos = (0., 1., 1.)
        self.play.walk_to = Mock(return_value="ok")
        self.play.questgiver_hello = Mock()

        def use(guid):
            world.gossip = {"guid": guid, "quests": [{"id": 27724}]}

        world.gameobject_use = Mock(side_effect=use)
        cli.run_verb(world, None, "quest-list 206111 go=1 guid=0x15 wait=0", strict=True)
        world.gameobject_use.assert_called_once_with(21)
        self.play.questgiver_hello.assert_not_called()
        row = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((row["giver_guid"], row["requested_guid"], row["kind"]), ("21", "21", "go"))
        self.assertEqual(row["quests"][0]["quest"], 27724)
        self.assertEqual(row["quests"][0]["quest_status"], "none")
        self.assertFalse(row["quests"][0]["added_to_log"])
        self.assertEqual(row["window"], "gossip")
        self.assertIsNone(world._action_deadline)

    def test_quest_commands_never_fall_back_to_a_different_quest_giver(self):
        self.world.quest_discovery = cli.quests.QuestDiscovery(Mock())
        self.play.walk_to = Mock()
        self.play.quest_status = lambda q: "complete" if q == 12 else "none"
        for line in ("quest-list 32972", "quest-offer 32972 12", "accept 32972 13",
                     "turnin 32972 12", "turnin-go 32972 12", "accept-go 32972 13"):
            with self.subTest(line=line), self.assertRaises(cli.session.GameplayStopped) as exc:
                cli.run_verb(self.world, None, line + " guid=9 wait=0", strict=True)
            self.assertIn("guid=9", exc.exception.details["reason"])
            self.assertIsNone(self.world._action_deadline)
        self.play.walk_to.assert_not_called()

    def test_gossip_rejects_malformed_options_before_approaching(self):
        self.play.goto_object = Mock()
        for args in ("", "-1", "33 go=0", "33 guid=0", "33 guid=1 guid=2", "33 wai=0", "33 wait=nan"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                cli.run_verb(self.world, None, "gossip-open " + args, strict=True)
        self.play.goto_object.assert_not_called()

    def test_exact_goto_does_not_walk_to_a_different_spawn_or_a_hint(self):
        self.play.walk_to = Mock()
        self.play.stuck = Mock(side_effect=ValueError("missing"))
        for line in ("goto-npc 32972 guid=9 near=1,2,3 wait=0", "goto-go 32972 guid=7 wait=0",
                     "gossip-open 32972 guid=8 wait=0", "talk 32972 guid=8 wait=0"):
            with self.subTest(line=line), self.assertRaisesRegex(ValueError, "missing"):
                cli.run_verb(self.world, None, line, strict=True)
        self.play.walk_to.assert_not_called()

    def test_nearest_gameobject_reports_its_identity_without_an_explicit_guid(self):
        obj = self.play.objs[10] = cli.TrackedObject(10, 5)
        obj.fields[cli.UF_ENTRY] = 171938
        obj.pos = (1., 1., 1.)
        self.play.walk_to = Mock(return_value="ok")
        cli.run_verb(self.world, None, "goto-go 171938 wait=0", strict=True)
        row = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((row["guid"], row["kind"], row["requested_guid"]), ("10", "go", None))

    def test_invalid_guid_range_and_wait_fail_before_approach(self):
        self.play.goto_object = Mock()
        for bad in ("guid=0", "guid=-3", "guid=1 guid=2", "guid=18446744073709551616",
                    "range=nan", "wait=-1", "wait=inf", "timeout=-1", "timeout=inf", "timeout=nan"):
            with self.subTest(option=bad), self.assertRaises(ValueError):
                cli.run_verb(self.world, None, "goto-npc 32972 " + bad, strict=True)
        self.play.goto_object.assert_not_called()

    def test_targeted_item_timeout_includes_search_and_leaves_the_item_untouched(self):
        self.play.find_item = Mock(return_value=(255, 25, 17))
        self.play.use_item_target = Mock()
        self.world.pump = Mock(side_effect=cli.session.ActionDeadlineExceeded)
        for how in ("on=npc:32972", "at=go:32972"):
            with self.subTest(how=how), self.assertRaises(cli.session.GameplayStopped) as caught:
                cli.run_verb(self.world, None, f"use-item 117 {how} guid=9 timeout=.4 wait=8", strict=True)
            self.assertEqual(caught.exception.details["reason"], "timeout entry=117 guid=9")
            self.assertIsNone(self.world._action_deadline)
        self.play.use_item_target.assert_not_called()

    def test_search_deadline_is_shared_and_restored_for_each_command(self):
        world = self.world
        world._action_deadline = 80
        clock = [10.]

        def advance(_):
            clock[0] = 11.
            world.check_action_budget()

        world.pump = advance
        self.play.walk_to = Mock()
        self.play.use_gameobject = Mock()
        for verb in ("goto-npc", "goto-go", "use-go", "gossip-open", "talk"):
            clock[0] = 10.
            with self.subTest(command=verb), patch.object(cli.time, "monotonic", side_effect=lambda: clock[0]):
                with self.assertRaises(cli.session.GameplayStopped) as caught:
                    cli.run_verb(world, None, f"{verb} 32972 guid=9 wait=4 timeout=0.4", strict=True)
                self.assertEqual(caught.exception.details["reason"], "timeout entry=32972 guid=9")
                self.assertEqual(world._action_deadline, 80)
        self.play.walk_to.assert_not_called()
        self.play.use_gameobject.assert_not_called()
        world.emit.assert_not_called()

    def test_preparation_and_interaction_do_not_get_a_fresh_budget(self):
        self.play._ensure_hunter_pet = Mock(side_effect=cli.session.ActionDeadlineExceeded)
        self.play.goto_object = Mock(return_value=self.npc)
        with self.assertRaises(cli.session.GameplayStopped):
            cli.run_verb(self.world, None, "goto-npc 32972 timeout=1", strict=True)
        self.play.goto_object.assert_not_called()
        self.play.use_gameobject = Mock(side_effect=cli.session.ActionDeadlineExceeded)
        with self.assertRaises(cli.session.GameplayStopped):
            cli.run_verb(self.world, None, "use-go 32972 timeout=1", strict=True)
        self.play.use_gameobject.assert_called_once()
        self.assertIsNone(self.world._action_deadline)
        self.world.emit.assert_not_called()

    def test_detour_keeps_the_same_walk_and_reacquires_the_exact_npc(self):
        def walk(goal, *args, **kwargs):
            self.assertEqual(goal(), self.npc.pos)
            self.lose_sight()
            self.create(8, 32972, (5., 0., 1.))
            self.assertEqual(goal(), self.npc.pos)
            self.assertEqual(goal(), self.npc.pos)
            returned = self.create(7, 32972, (80., 0., 1.))
            self.assertEqual(goal(), returned.pos)
            self.world.pos = returned.pos
            return "ok"

        self.play.walk_to = Mock(side_effect=walk)
        found = self.play.goto_object("quest-list", [], 32972, ("unit",), 3.5, 40., 10.)
        self.assertIs(found, self.play.objs[7])
        self.assertIsNot(found, self.npc)
        self.play.walk_to.assert_called_once()
        signals = [json.loads(call.kwargs["data"])["status"] for call in self.world.emit.call_args_list]
        self.assertEqual(signals, ["out_of_view", "visible_again"])

    def test_arriving_at_an_empty_position_never_authorizes_interaction(self):
        def walk(goal, *args, **kwargs):
            self.lose_sight()
            self.world.pos = goal()
            return "ok"

        self.play.walk_to = walk
        self.play.stuck = Mock(side_effect=ValueError("gone"))
        with self.assertRaisesRegex(ValueError, "gone"):
            self.play.goto_object("turnin", [], 32972, ("unit",), 3.5, 40., 10.)
        self.assertEqual(self.play.stuck.call_args.args[2], "target-gone entry=32972")

    def test_destroy_map_change_and_wrong_entry_do_not_continue(self):
        approach = npc_approach.Approach(self.world, self.npc, None)
        self.play._forget(7)
        self.assertIsNone(approach.goal())
        self.create(7, 15, self.npc.pos)
        self.assertIsNone(approach.goal())
        self.create(7, 32972, self.npc.pos)
        self.world.map_id = 0
        self.assertIsNone(approach.goal())
        self.world.emit.assert_not_called()
