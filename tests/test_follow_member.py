import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import follow_member


class FollowingTests(unittest.TestCase):
    def setUp(self):
        self.member = {"name": "Seryne", "guid": "7", "online": True}
        self.other = SimpleNamespace(kind="player", position=Mock(return_value=(6, 0, 0)),
                                     alive=lambda: True, seated_transport=None, deck_attachment=None)
        play = SimpleNamespace(objs={7: self.other}, pending_worldport=None, rooted=False, vehicle=False,
                               on_taxi=lambda: False, flight=SimpleNamespace(airborne=False),
                               in_combat=lambda: False, is_dead=lambda: False, walk_to=Mock())
        party = SimpleNamespace(group={"guid": "5", "members": [self.member]})
        self.world = SimpleNamespace(party=party, char_guid=1, map_id=1, pos=(0, 0, 0), on_transport=False,
                                     play=play, emit=Mock(), pump=Mock(), resolve_target=Mock(return_value=7))

    def execute(self, **options):
        follow_member.execute(self.world, ["Seryne"], ["Seryne"], options)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_walk_tracks_the_same_member_and_checks_the_mesh(self):
        def walk(goal, radius, *args, **kwargs):
            self.assertEqual(goal(), (6, 0, 0))
            self.other.position.return_value = (14, 0, 0)
            self.assertEqual(goal(), (14, 0, 0))
            self.assertTrue(kwargs["require_path"])
            self.assertTrue(kwargs["stop_on_transfer"])
            self.assertFalse(kwargs["allow_ground_links"])
            self.world.pos = (11, 0, 0)
            return "ok"

        self.world.play.walk_to = walk
        result = self.execute()
        self.assertEqual((result["status"], result["distance"]), ("arrived", 3))
        self.assertEqual(self.execute()["walks"], 0)

    def test_timed_follow_resumes_if_a_nearby_member_moves(self):
        now = [0.0]
        self.other.position.return_value = (2, 0, 0)

        def pump(seconds):
            now[0] += seconds
            self.other.position.return_value = (8, 0, 0)

        def walk(goal, *args, **kwargs):
            self.world.pos = (7, 0, 0)
            return "ok"

        self.world.pump = pump
        self.world.play.walk_to = walk
        with patch.object(follow_member.time, "monotonic", side_effect=lambda: now[0]):
            result = self.execute(seconds=1)
        self.assertEqual((result["status"], result["walks"], result["elapsed_seconds"]), ("followed", 1, 1))

    def test_partial_mesh_and_lost_member_stop_the_walk(self):
        self.world.play.nav_path = lambda start, goal: ([start, (1, 0, 0)], "partial")

        def no_path(goal, *args, **kwargs):
            points, status = kwargs["pathfinder"](self.world.pos, goal())
            self.assertIsNone(points)
            return status

        self.world.play.walk_to = no_path
        self.assertEqual(self.execute()["reason"], "partial_path")

        def leave(goal, *args, **kwargs):
            self.world.party.group = None
            self.assertIsNone(goal())
            return "gone"

        self.world.play.walk_to = leave
        self.assertEqual(self.execute()["status"], "group_changed")
        self.assertEqual(self.execute()["status"], "not_grouped")

    def test_only_a_visible_group_member_on_foot_can_be_followed(self):
        self.world.resolve_target.return_value = 1
        self.assertEqual(self.execute()["status"], "self")
        self.world.resolve_target.return_value = 8
        self.assertEqual(self.execute()["status"], "not_member")
        self.world.resolve_target.return_value = 7
        self.world.play.in_combat = lambda: True
        self.assertEqual(self.execute()["status"], "in_combat")
        self.world.play.in_combat = lambda: False
        self.other.seated_transport = 8
        self.assertEqual(self.execute()["status"], "member_on_transport")
        self.world.play.objs.clear()
        self.assertEqual(self.execute()["status"], "not_visible")
        self.member["online"] = False
        self.assertEqual(self.execute()["status"], "offline")
        for invalid in ({"range": "nan"}, {"seconds": "inf"}, {"range": "-1"}, {"fight": "1"}):
            with self.assertRaises(ValueError):
                self.execute(**invalid)
        self.world.play.walk_to.assert_not_called()
