import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import _session_budget
from wowcli.gameplay import pvp, pvp_bases, pvp_capture


class ApproachTests(unittest.TestCase):
    def setUp(self):
        self.play = SimpleNamespace(objs={}, combat=SimpleNamespace(auras={}), is_dead=lambda: False,
                                    vehicle=False, flight=SimpleNamespace(airborne=False),
                                    walk_to=Mock(), _wait=lambda condition, _: condition())
        self.match = pvp.PvpMatch()
        self.match.objective_icons["blacksmith"] = "neutral"
        self.match.refresh_scoreboard = Mock(return_value=True)
        self.score(0)
        self.world = SimpleNamespace(play=self.play, pvp_match=self.match, char_guid=7, map_id=529, events=[],
                                     pos=(1280, 1250, -10), on_transport=False, emit=Mock(), casts=Mock())
        self.point = pvp_bases.BANNER_POSITIONS[529]["blacksmith"]

    def score(self, value):
        self.match.scoreboard = {"finished": False, "players": [
            {"guid": "7", "team": "alliance", "objectives": {"bases_assaulted": value}},
        ]}

    def capture(self, *args):
        pvp_capture.execute(self.world, list(args or ("blacksmith", "approach=1")))
        event = self.world.emit.call_args
        self.assertEqual(event.args[0], "pvp_capture_result")
        return json.loads(event.kwargs["data"])

    def test_static_points_keep_visibility_and_ownership_distinct(self):
        fields = self.match.snapshot(self.world)
        self.assertEqual(len(fields["capture_points"]), 5)
        self.assertEqual(fields["capture_banners"], [])
        point = next(p for p in fields["capture_points"] if p["point"] == "blacksmith")
        self.assertFalse(point["banner_visible"])
        self.assertEqual(point["state"], "neutral")
        self.assertNotIn("guid", point)
        self.world.map_id = 761
        self.world.pos = pvp_bases.BANNER_POSITIONS[761]["mine"]
        fields = self.match.snapshot(self.world)
        self.assertEqual(len(fields["capture_points"]), 3)
        self.assertEqual(fields["capture_points"][0]["point"], "mine")
        self.assertIsNone(fields["capture_points"][0]["state"])

    def test_requires_explicit_approach_and_a_live_banner(self):
        self.assertEqual(self.capture("blacksmith")["status"], "banner_unavailable")
        self.play.walk_to.assert_not_called()
        self.play.walk_to.return_value = "ok"
        self.assertEqual(self.capture()["status"], "banner_unavailable")
        self.play.walk_to.assert_called_once()
        self.world.casts.run.assert_not_called()

    def test_walks_to_static_position_then_uses_fresh_guid_and_player_credit(self):
        def walk(goal, radius, *_, **options):
            self.assertTrue(options["require_path"])
            self.assertEqual(tuple(goal()), self.point)
            self.assertFalse(options["abort_fn"]())
            first = radius == pvp_capture.APPROACH_RANGE
            guid = 38 if first else 42
            banner = SimpleNamespace(guid=guid, entry=180088, kind="go", position=lambda: self.point)
            self.world.pos = (self.point[0] + (18 if first else 1), *self.point[1:])
            self.play.objs = {guid: banner}
            return "ok"

        def cast(_world, spell, guid, _timeout):
            self.assertEqual((spell, guid), (21651, 42))
            self.match.objective_icons["blacksmith"] = "alliance_contested"
            self.score(1)
            return {"status": "executed"}

        self.play.walk_to.side_effect = walk
        self.world.casts.run.side_effect = cast
        result = self.capture("blacksmith", "timeout=90", "approach=1")
        self.assertEqual((result["status"], result["banner_guid"]), ("assaulted", "42"))
        self.assertEqual(self.play.walk_to.call_count, 2)

    def test_ownership_change_while_approaching_cancels_the_interaction(self):
        def walk(*_, **options):
            self.match.objective_icons["blacksmith"] = "alliance_contested"
            self.assertTrue(options["abort_fn"]())
            return "abort"
        self.play.walk_to.side_effect = walk
        self.assertEqual(self.capture()["status"], "already_held")
        self.world.casts.run.assert_not_called()

    def test_preparation_and_closed_routes_never_open_the_banner(self):
        self.match.observe_start_countdown(self.world, {"duration_ms": 120000, "remaining_ms": 15000})
        result = self.capture()
        self.assertEqual(result["status"], "preparing")
        self.assertGreater(result["remaining_ms"], 0)
        self.match.start_countdown = None
        self.play.combat.auras[7] = {2: (0, {"spell_id": 44521})}
        self.assertEqual(self.capture()["status"], "preparing")
        self.play.walk_to.assert_not_called()
        self.play.combat.auras.clear()
        self.play.walk_to.return_value = "no_path"
        self.assertEqual(self.capture()["status"], "banner_unreachable")
        self.world.casts.run.assert_not_called()

    def test_map_change_during_approach(self):
        def walk(*_, **options):
            self.world.map_id = 0
            self.assertTrue(options["abort_fn"]())
            return "abort"
        self.play.walk_to.side_effect = walk
        self.assertEqual(self.capture()["status"], "character_unavailable")
        self.world.casts.run.assert_not_called()

    def test_options_and_step_budget(self):
        args = SimpleNamespace(hold=0, max_session=0)
        self.assertEqual(_session_budget(args, ["pvp-capture blacksmith approach=1"]), 244)
        self.assertEqual(_session_budget(args, ["pvp-capture mine timeout=200 approach=1"]), 264)
        for options in (["approach=maybe"], ["timeout=1", "timeout=4"], ["approach=1"] * 2, ["timeout=0"]):
            with self.assertRaises(ValueError):
                self.capture("blacksmith", *options)
        self.world.map_id = 628
        with self.assertRaises(ValueError):
            self.capture("docks", "approach=1")
        self.play.walk_to.assert_not_called()
