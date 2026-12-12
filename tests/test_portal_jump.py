import json
import math
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import portal_jump, travel
from wowcli.gameplay.area_triggers import AreaTrigger
from wowcli.portal_data import Portal


WINDOW = AreaTrigger(3528, 0, (-7510.87, -1035.87, 182.952), 1, 0., (3.833, .3611, 2.056), .7156)
EXIT = (1091.89, -466.985, -105.084)
PORTAL = Portal(WINDOW, "Molten Core", 409, EXIT)


class WindowTests(unittest.TestCase):
    def setUp(self):
        self.start = portal_jump._point(WINDOW, -1.4, -1.4)
        self.end = portal_jump._point(WINDOW, .435, -1.18)
        hit = SimpleNamespace(point=self.end)
        self.model = SimpleNamespace(first_hit=lambda m, a, b: hit if a[:2] == b[:2] else None)
        self.play = SimpleNamespace(walk_to=Mock(return_value="ok"), pos_corrected=0, run_speed=lambda: 7.,
                                    flight=SimpleNamespace(airborne=False), posture=Mock(), rooted=False,
                                    vehicle=False, pending_worldport=None, is_dead=lambda: False, on_taxi=lambda: False,
                                    transfer_aborts={}, cross_map_arrival=None, _wait=Mock())
        self.world = SimpleNamespace(play=self.play, map_id=0, pos=self.start, char_guid=5, _mguid=lambda: 5,
                                     char_race=1, client_catalog=None, on_transport=False, emit=Mock(),
                                     move_fall=Mock(), move_stop=Mock(), pump=Mock())

    def cross(self, timeout=12):
        with patch.object(portal_jump.flight_route, "model_data", return_value=self.model):
            return travel._cross(self.world, PORTAL, lambda: timeout)

    def test_window_plan_excludes_the_closer_conversation_or_another_entrance(self):
        alternate = Portal(AreaTrigger(3529, 0, self.start, 0, 4., (0., 0., 0.), 0.), "Other", 409, EXIT)
        with patch.object(travel, "available_edges", return_value=[alternate, PORTAL]):
            travel.execute(self.world, "travel-route", ["409", "window"])
            result = json.loads(self.world.emit.call_args.kwargs["data"])
            self.assertEqual(result["legs"][0]["trigger_id"], 3528)
            self.assertEqual(result["legs"][0]["movement"], "jump")
            self.play.walk_to.assert_not_called()
        with self.assertRaises(ValueError):
            travel.execute(self.world, "travel-route", ["230", "window"])

    def test_arc_passes_through_window_and_lands_on_checked_sill(self):
        heading, speed, arc = portal_jump._arc(self.model, WINDOW, self.start, self.end, 7.)
        self.assertTrue(any(WINDOW.contains(point) for _, point in arc))
        self.assertAlmostEqual(heading, WINDOW.yaw + math.pi / 2)
        self.assertAlmostEqual(arc[-1][0] * speed, math.dist(self.start[:2], self.end[:2]))
        self.assertLess(math.dist(arc[-1][1], self.end), 1e-5)
        self.assertIsNone(portal_jump._arc(self.model, WINDOW, self.start, self.end, 1.))

    def test_missing_sill_and_body_collision_prevent_jump(self):
        self.model = None
        self.assertEqual(self.cross()["status"], "jump_clearance_unconfirmed")
        self.play.walk_to.assert_not_called()
        for point in (None, SimpleNamespace(point=(0, 0, 160)), SimpleNamespace(point=self.end)):
            self.model = SimpleNamespace(first_hit=Mock(return_value=point))
            self.assertEqual(self.cross()["status"], "jump_clearance_unconfirmed")
        self.world.move_fall.assert_not_called()

    def test_waits_for_transfer_even_after_landing_and_ignores_old_arrival(self):
        self.play.cross_map_arrival = {"kind": "cross_map", "map_id": 409, "position": EXIT}
        self.assertEqual(self.cross()["status"], "portal_unconfirmed")
        self.assertTrue(self.world.move_fall.call_args.kwargs["landed"])
        self.world.move_stop.assert_called_once()

    def test_map_transfer_during_jump_stops_old_movement_and_checks_position(self):
        for position, expected in ((EXIT, "arrived"), ((0, 0, 0), "unexpected_arrival")):
            def transfer(point, *args, **kwargs):
                if WINDOW.contains(point):
                    self.world.map_id = 409
                    self.play.cross_map_arrival = {"kind": "cross_map", "map_id": 409, "position": position}

            self.world.map_id = 0
            self.world.move_fall.side_effect = transfer
            self.assertEqual(self.cross()["status"], expected)
            self.assertFalse(self.world.move_fall.call_args.kwargs["landed"])
            self.world.move_stop.assert_not_called()

    def test_dalaran_well_routes_via_the_rim_then_confirms_transfer_in_the_shaft(self):
        trigger = AreaTrigger(5273, 571, (5886.27, 651.45, 640.), 0, 6., (0., 0., 0.), 0.)
        well = Portal(trigger, "Dalaran Well", 571, (5794., 562., 629.3))
        start = portal_jump.WELL_RIM
        calls = []

        def path(a, b, **kw):
            calls.append(b)
            return ([a, b], "ok") if b == start else (None, "nopath")

        self.world.map_id = 571
        self.world.pos = (5875., 651., 645.8)
        self.play.nav_path = path
        self.assertEqual(travel.plan_ground_route(self.world, [well], 571, well.destination), [well])
        self.assertEqual(travel.describe_leg(well)["approach_point"], start)
        self.assertNotIn(trigger.center, calls)
        self.world.pos = start
        self.play.teleport_arrival = None

        def floor(m, a, b):
            self.assertEqual(m, 571)
            return SimpleNamespace(point=(*a[:2], 633.65)) if a[:2] == b[:2] else None

        def transfer(point, *args, **kwargs):
            if trigger.contains(point):
                self.play.pos_corrected += 1
                self.play.teleport_arrival = {"kind": "same_map", "map_id": 571, "position": well.destination}
                self.world.pos = well.destination

        self.model.first_hit = floor
        self.world.move_fall.side_effect = transfer
        with patch.object(portal_jump.flight_route, "model_data", return_value=self.model):
            result = travel._cross(self.world, well, lambda: 15)
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(self.world.pos, well.destination)
        self.world.move_stop.assert_not_called()

    def test_dalaran_well_rejects_an_unknown_floor(self):
        trigger = AreaTrigger(5273, 571, (5886.27, 651.45, 640.), 0, 6., (0., 0., 0.), 0.)
        self.assertIsNone(portal_jump._landing(self.model, trigger))

    def test_short_budget_and_position_corrections_stop_movement(self):
        self.assertEqual(self.cross(.3)["status"], "timed_out")
        self.world.move_fall.assert_not_called()
        self.world.pump.side_effect = lambda dt: setattr(self.play, "pos_corrected", 1)
        self.assertEqual(self.cross()["status"], "jump_interrupted")
        self.world.move_fall.assert_called_once()
        self.world.move_stop.assert_not_called()
