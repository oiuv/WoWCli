import math
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import flight_journey, flight_launch, travel
from wowcli.gameplay.area_triggers import AreaTrigger
from wowcli.portal_data import Portal


class FlightJourneyTests(unittest.TestCase):
    def test_local_syntax_and_cross_map_options(self):
        parse = flight_journey.arguments
        self.assertEqual(parse("fly-route", ["-248,1023"]), (None, (-248.0, 1023.0), None, None))
        self.assertEqual(parse("fly-travel", ["530", "-248,1023", "mount=32235", "timeout=100"]),
                         (530, (-248.0, 1023.0), 32235, 100.0))
        with self.assertRaises(ValueError):
            parse("fly-route", ["530", "-248,1023", "mount=32235"])

    def test_cross_map_preview_ranks_exit_using_xy_and_moves_no_character(self):
        def crossing(id_, exit_x):
            trigger = AreaTrigger(id_, 0, (0.0, 0.0, 0.0), 0, 2.0, (0.0, 0.0, 0.0), 0.0)
            return Portal(trigger, "Portal", 530, (exit_x, 0.0, 125.0))
        farther, nearer = crossing(1, 300.0), crossing(2, 100.0)
        world = SimpleNamespace(map_id=0, pos=(0.0, 0.0, 0.0), client_catalog=Mock(), char_race=1,
                                play=SimpleNamespace(pending_worldport=None, walk_to=Mock()))
        with patch.object(travel, "available_edges", return_value=[farther, nearer]),                 patch.object(flight_journey, "plan_local", return_value={"status": "model_clearance"}) as plan:
            result = flight_journey.preview(world, 530, (101.0, 0.0), None, None)
        self.assertEqual(result["status"], "planned")
        self.assertEqual(result["legs"][0]["trigger_id"], 2)
        self.assertEqual(result["arrival_preview"]["status"], "model_clearance")
        plan.assert_called_once_with(None, 530, nearer.destination, (101.0, 0.0), None)
        world.play.walk_to.assert_not_called()

    def test_cross_map_flight_uses_observed_arrival_and_server_permission(self):
        landing = (70.0, 80.0, 30.0)
        destination = (120.0, 80.0)
        world = SimpleNamespace(map_id=0, pos=(0.0, 0.0, 0.0), client_catalog=Mock(), char_race=1,
                                play=SimpleNamespace(_wait=Mock()))
        flight = Mock(airborne=False)
        flight.available.return_value = True
        flight._readiness.return_value = "flight_unavailable"
        observe_mount = Mock(return_value={"mounted": True})

        def cross(world, edges, target_map, goal, budget, *, routing_destination, approach):
            self.assertEqual(routing_destination, destination)
            self.assertIsNone(goal)
            self.assertTrue(0 < budget.remaining() <= 180)
            world.map_id, world.pos = target_map, landing
            return {"status": "arrived", "legs": [{"kind": "transport", "status": "arrived"}]}

        with patch.object(travel, "available_edges", return_value=[Mock()]),                 patch.object(travel, "follow_route", side_effect=cross),                 patch.object(flight_journey, "plan_local") as plan:
            result = flight_journey.follow(world, flight, 530, destination, 32235, travel.TravelDeadline(180),
                                           observe_mount, Mock(), None)
        self.assertEqual(result["status"], "flight_unavailable")
        self.assertEqual(result["flight_start"], landing)
        self.assertEqual(result["legs"][0]["kind"], "transport")
        plan.assert_not_called()
        flight._follow_plan.assert_not_called()

    def test_covered_arrival_uses_full_ground_path_and_replans_from_actual_position(self):
        start = (10.0, 20.0, 30.0)
        goal = (22.0, 20.0, 30.0)
        actual = (22.15, 20.0, 30.0)
        destination = (100.0, 20.0)
        world = SimpleNamespace(map_id=530, pos=start)
        flight = Mock(airborne=False)

        def walk(target, *args, **kwargs):
            self.assertEqual(target(), goal)
            self.assertTrue(kwargs["require_path"])
            world.pos = actual
            return "ok"

        world.play = SimpleNamespace(pending_worldport=None, ground_speed=lambda: 7.0,
                                     nav_path=Mock(return_value=([start, goal], "ok")),
                                     walk_to=Mock(side_effect=walk))
        plan = {"status": "planned", "departure": actual}
        flight._readiness.return_value = None
        flight._follow_plan.return_value = "landed"
        with patch.object(flight_launch, "RADII", (12.,)), patch.object(flight_launch, "BEARINGS", (0.,)), \
                patch.object(flight_journey, "plan_local", side_effect=[
                    {"status": "takeoff_surface_unavailable"}, {"status": "planned"}, plan]) as local:
            result = flight_journey.follow(world, flight, 530, destination, None, travel.TravelDeadline(40),
                                           lambda: {"mounted": True}, Mock(), None)
        self.assertEqual(result["ground_takeoff"], actual)
        self.assertEqual(result["flight_plan"], plan)
        self.assertEqual(result["status"], "landed")
        self.assertAlmostEqual(math.dist(world.play.nav_path.call_args.args[1], goal), 0.0)
        self.assertFalse(world.play.nav_path.call_args.kwargs["allow_partial"])
        self.assertEqual(local.call_args.args[2], actual)
