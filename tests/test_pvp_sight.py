import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import _session_budget
from wowcli.gameplay import pvp, pvp_sight as sight


class ShadowSightTests(unittest.TestCase):
    def setUp(self):
        self.play = SimpleNamespace(objs={}, combat=SimpleNamespace(auras={}), pending_worldport=None,
                                    is_dead=lambda: False, vehicle=False, flight=SimpleNamespace(airborne=False),
                                    walk_to=Mock(return_value="ok"), _wait=Mock())
        self.world = SimpleNamespace(play=self.play, char_guid=1, map_id=559, pos=(0, 0, 0),
                                     on_transport=False, pvp_match=pvp.PvpMatch())

    def spawn(self, guid=9, entry=184663, distance=12):
        self.play.objs[guid] = SimpleNamespace(guid=guid, kind="go", entry=entry,
                                               position=lambda: (distance, 0, 0))

    def aura(self, guid):
        self.play.combat.auras[guid] = {0: (0, {"spell_id": sight.SPELL})}

    def run_sight(self, command):
        with patch.object(sight, "emit_data") as emit:
            sight.execute(self.world, command.split())
        self.assertEqual(emit.call_args.args[1], "pvp_sight_result")
        return emit.call_args.args[2]

    def test_all_arenas_report_only_observed_positions_and_clear_on_exit(self):
        self.assertEqual(set(sight.POINTS), pvp.ARENA_MAPS)
        self.spawn()
        self.spawn(10, 184664, 3)
        self.play.objs[10].kind = "unit"
        for self.world.map_id, names in sight.POINTS.items():
            snapshot = self.world.pvp_match.snapshot(self.world)
            points = snapshot["shadow_sight"]["points"]
            self.assertEqual([p["point"] for p in points], list(names))
            self.assertEqual((points[0]["distance"], points[1]["visible"]), (12, False))
            self.assertIsNone(points[1]["position"])
            if self.world.map_id == 617:
                self.assertIn("waterfall", snapshot["arena_hazards"])
        self.world.map_id = 0
        self.assertNotIn("shadow_sight", self.world.pvp_match.snapshot(self.world))
        self.assertEqual(self.run_sight("take")["status"], "outside_arena")

    def test_visible_objects_during_preparation_do_not_start_a_walk(self):
        self.spawn()
        self.play.combat.auras[1] = {0: (0, {"spell_id": sight.PREPARATION})}
        self.assertTrue(self.run_sight("status")["preparing"])
        self.assertEqual(self.run_sight("take")["status"], "preparing")
        self.play.combat.auras.clear()
        self.world.pvp_match.start_countdown = (559, 60000, 101)
        with patch.object(pvp.time, "monotonic", return_value=98):
            self.assertEqual(self.run_sight("take")["status"], "preparing")

            def start(check, timeout, step):
                self.assertFalse(check())
                self.world.pvp_match.start_countdown = None
                self.assertTrue(check())

            self.play._wait.side_effect = start
            self.assertEqual(self.run_sight("wait")["status"], "visible")
        self.play.walk_to.assert_not_called()

    def test_wait_for_named_point_does_not_move(self):
        self.spawn()

        def appear(check, timeout, step):
            self.assertTrue(0 < timeout <= 12)
            self.assertFalse(check())
            self.spawn(10, 184664)
            self.assertTrue(check())

        self.play._wait.side_effect = appear
        result = self.run_sight("wait north timeout=12")
        self.assertEqual((result["status"], result["guid"]), ("visible", "10"))
        self.play.walk_to.assert_not_called()

    def test_nearest_visible_pickup_requires_personal_aura(self):
        self.spawn()
        self.spawn(10, 184664, 4)
        self.aura(2)

        def walk(point, stop_range, verb, args, **options):
            self.assertEqual(point(), (4, 0, 0))
            self.assertTrue(options["require_path"])
            self.assertFalse(options["abort_fn"]())
            self.aura(1)
            self.assertTrue(options["abort_fn"]())
            return "abort"

        self.play.walk_to.side_effect = walk
        result = self.run_sight("take")
        self.assertEqual((result["status"], result["point"]), ("acquired", "north"))
        self.assertEqual((result["spell_id"], result["active"], result["distance"]), (34709, True, 4))
        self.assertNotIn("movement", result)
        self.assertEqual(self.run_sight("take south")["status"], "already_active")
        self.play.walk_to.assert_called_once()

    def test_disappearance_waits_for_late_aura_without_switching_points(self):
        self.spawn()
        self.spawn(10, 184664, 2)

        def lost(point, *args, **kw):
            self.assertEqual(point(), (12, 0, 0))
            self.world.pos = point()
            self.play.objs.pop(9)
            self.assertTrue(kw["abort_fn"]())
            return "abort"

        self.play.walk_to.side_effect = lost
        self.assertEqual(self.run_sight("take south")["status"], "pickup_gone")
        self.spawn()
        self.play._wait.side_effect = lambda *args, **kw: self.aura(1)
        self.assertEqual(self.run_sight("take south")["status"], "acquired")

    def test_aura_on_the_way_does_not_confirm_the_requested_point(self):
        self.spawn()
        self.spawn(10, 184664, 2)

        def cross_other_point(*args, **options):
            self.aura(1)
            return "abort"

        self.play.walk_to.side_effect = cross_other_point
        result = self.run_sight("take south")
        self.assertEqual((result["status"], result["active"], result["distance"]), ("point_unconfirmed", True, 12))

    def test_session_allows_for_preparation_and_the_longest_spawn_delay(self):
        args = SimpleNamespace(hold=0, max_session=0)
        self.assertGreater(sight.WAIT_TIMEOUT, 60 + 90)
        self.assertEqual(_session_budget(args, ["pvp-sight wait"]), sight.WAIT_TIMEOUT + 64)
        self.assertEqual(_session_budget(args, ["pvp-sight take"]), sight.TAKE_TIMEOUT + 64)
        self.assertEqual(_session_budget(args, ["pvp-sight wait north timeout=200"]), 264)

    def test_failed_routes_and_movement_alone_do_not_award_the_buff(self):
        self.assertEqual(self.run_sight("take")["status"], "not_visible")
        self.spawn()
        self.assertEqual(self.run_sight("take")["status"], "pickup_unconfirmed")
        self.play.walk_to.return_value = "stuck"
        self.assertEqual(self.run_sight("take")["status"], "unreachable")

    def test_wait_stops_on_exit_or_final_score(self):
        self.play._wait.side_effect = lambda *a, **kw: setattr(self.world, "map_id", 0)
        self.assertEqual(self.run_sight("wait")["status"], "arena_left")
        self.world.map_id = 559
        self.world.pvp_match.scoreboard = {"finished": True}
        self.assertEqual(self.run_sight("take")["status"], "match_finished")

    def test_usage_and_unknown_points(self):
        for line in ("", "run", "status north", "take west", "wait north north", "wait timeout=0",
                     "take timeout=inf", "take timeout=nan"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                sight.execute(self.world, line.split())
