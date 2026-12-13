from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import flight_journey, flight_launch, travel


class FlightLaunchTests(unittest.TestCase):
    def setUp(self):
        self.start = (0., 0., 10.)
        self.near = (12., 0., 10.)
        self.far = (24., 0., 10.)
        self.destination = (80., 40.)
        self.play = Mock(pending_worldport=None, spellbook_seen=True, known_spells={32235, 100})
        self.play.ground_speed.return_value = 7.
        self.world = SimpleNamespace(map_id=1, pos=self.start, play=self.play, client_catalog=Mock())
        self.world.client_catalog.known_mount_spells.return_value = [{"spell_id": 32235}]
        self.flight = Mock(airborne=False)
        self.flight.available.return_value = True
        self.flight._readiness.return_value = None
        self.flight._follow_plan.return_value = "landed"
        self.observe = Mock(return_value={"mounted": False})
        self.terrain, self.collision = Mock(), Mock()
        self.blocked = {"status": "takeoff_surface_unavailable"}
        self.plan = {"status": "planned", "waypoints": [(24., 0., 30.), (80., 40., 15.)]}

        for attr, value in (("BEARINGS", (0.,)), ("RADII", (12., 24.))):
            patcher = patch.object(flight_launch, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)

        def nav(start, goal, *, allow_partial):
            self.assertFalse(allow_partial)
            if goal == self.near:
                return [start, (6., 24., 10.), goal], "ok"
            return [start, goal], "ok"

        self.play.nav_path.side_effect = nav
        planner = patch.object(flight_journey, "plan_local",
                               side_effect=lambda t, m, p, *a, **kw: self.blocked if p == self.start else self.plan)
        self.local = planner.start()
        self.addCleanup(planner.stop)

    def preview(self, airborne=False):
        return flight_journey.departure(self.world, airborne, self.destination, self.terrain, self.collision)

    def follow(self, spell=32235, timeout=90.):
        return flight_journey.follow(self.world, self.flight, 1, self.destination, spell, travel.TravelDeadline(timeout),
                                     self.observe, self.terrain, self.collision)

    def test_preview_prefers_short_walk_over_nearby_site_behind_a_wall(self):
        plan = self.preview()
        self.assertEqual(plan["ground_start"], self.start)
        self.assertEqual(plan["ground_takeoff"], self.far)
        self.assertEqual(plan["ground_distance"], 24.)
        self.assertEqual(self.world.pos, self.start)
        self.play.walk_to.assert_not_called()
        self.flight._follow_plan.assert_not_called()

    def test_airborne_or_distant_obstacle_never_searches_for_a_walk(self):
        self.assertEqual(self.preview(True), self.blocked)
        self.blocked = {"status": "model_clearance", "obstacle": {"position": (80., 40., 18.)}}
        self.assertEqual(self.preview(), self.blocked)
        self.play.nav_path.assert_not_called()
        self.blocked["obstacle"]["position"] = (0., .75, 18.)
        self.assertEqual(self.preview()["ground_takeoff"], self.far)

    def test_only_complete_ground_paths_reaching_both_endpoints(self):
        self.play.nav_path.side_effect = None
        for path, status in (([self.start, self.near], "partial"), ([(7., 8., 0.), self.far], "ok"),
                             ([self.start, (4., 0., 10.)], "ok")):
            self.play.nav_path.return_value = path, status
            self.assertEqual(self.preview(), self.blocked)
        self.play.walk_to.assert_not_called()

    def test_terrain_only_planning_keeps_the_collision_label_and_stops_at_a_near_exit(self):
        self.collision = None
        self.play.nav_path.side_effect = lambda a, b, **kwargs: ([a, b], "ok")
        self.plan["collision"] = "terrain_only"
        preview = self.preview()
        self.assertEqual(preview["ground_takeoff"], self.near)
        self.assertEqual(preview["collision"], "terrain_only")
        self.play.nav_path.assert_called_once()
        self.play.walk_to.assert_not_called()

    def test_leave_character_in_place_for_missing_mount_bad_spell_or_short_budget(self):
        with patch.object(flight_journey.mounts, "summon") as summon:
            self.assertEqual(self.follow(None)["status"], "not_mounted")
            self.assertEqual(self.follow(777)["mount_result"]["status"], "not_known")
            self.assertEqual(self.follow(100)["mount_result"]["status"], "not_mount")
            self.assertEqual(self.follow(timeout=1.)["status"], "insufficient_time")
            summon.assert_not_called()
        self.play.walk_to.assert_not_called()

    def test_walk_then_summon_and_compute_the_flight_from_actual_takeoff(self):
        actual = (24., .15, 10.)

        def walk(point, *args, **kwargs):
            self.assertEqual(point(), self.far)
            self.assertTrue(kwargs["require_path"] and kwargs["stop_on_transfer"])
            self.assertFalse(kwargs["allow_ground_links"])
            self.world.pos = actual
            return "ok"

        def summon(world, spell, observe, timeout):
            self.assertEqual(world.pos, actual)
            self.observe.return_value = {"mounted": True}
            return {"status": "mounted"}

        self.play.walk_to.side_effect = walk
        with patch.object(flight_journey.mounts, "summon", side_effect=summon):
            result = self.follow()
        self.assertEqual(result["status"], "landed")
        self.assertEqual(result["ground_takeoff"], actual)
        self.assertEqual(self.local.call_args.args[2], actual)
        self.flight._follow_plan.assert_called_once()

    def test_transfer_or_missed_exit_prevents_summoning(self):
        with patch.object(flight_journey.mounts, "summon") as summon:
            self.play.walk_to.return_value = "transfer"
            self.assertEqual(self.follow()["status"], "unexpected_arrival")
            self.play.walk_to.return_value = "ok"
            self.assertEqual(self.follow()["status"], "launch_unreachable")
            summon.assert_not_called()
        self.flight._follow_plan.assert_not_called()
