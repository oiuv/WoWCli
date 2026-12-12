import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import npc_approach


class NpcApproachTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(char_guid=1, pos=(0., 0., 1.), map_id=1, on_transport=False, emit=Mock())
        self.play = self.world.play = cli.PlayState(self.world)
        self.npc = self.create(7, 32972, (83., 0., 1.))

    def create(self, guid, entry, point):
        npc = self.play.objs[guid] = cli.TrackedObject(guid, 3)
        npc.fields[cli.UF_ENTRY] = entry
        npc.pos = point
        return npc

    def lose_sight(self):
        self.play._update_object(struct.pack("<HIBIBB", 1, 1, 3, 1, 1, 7))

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
