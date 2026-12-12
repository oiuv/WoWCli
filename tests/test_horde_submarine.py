import json
import math
from types import SimpleNamespace as NS
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import horde_submarine as submarine, transport_ride, transports
from wowcli.transport_data import Dock, PathNode, Route, ROUTE_STATIONS


def crossing():
    stations = ROUTE_STATIONS[(203621, 2209)]
    docks = tuple(Dock(PathNode(i, 0, (0, 0, z), 2, wait), at, at + wait * 1000, 2.1, stations.get(i))
                  for i, z, at, wait in [(1, -40, 0, 5), (2, -5, 21234, 30),
                                         (20, -760, 163055, 20), (23, -679, 194879, 15)])
    return Route(19, 203621, "Submarine", "Horde Submarine", 9583, 209879, docks)


def actor(route):
    play = NS(on_taxi=lambda: False, run_speed=lambda: 7.0, is_dead=lambda: False,
              pending_worldport=None, vehicle=False, flight=NS(airborne=False), rooted=False, pos_corrected=0,
              posture=Mock(), objs={})
    return NS(map_id=0, pos=(0, 0, -5), play=play, transport_guid=None, on_transport=False,
              client_catalog=NS(transport_routes=[route]), emit=Mock(), move_forward=Mock(),
              board_natural=Mock(), move_stop=Mock(), move_fall=Mock(), pump=Mock())


def clear(a, b):
    return None


class SubmarineTests(unittest.TestCase):
    def test_station_selection_excludes_offshore_pauses_and_overland_routes(self):
        route = crossing()
        self.assertEqual([d.node.index for d in transport_ride.usable_docks(route)], [2, 23])
        self.assertEqual(list(transport_ride.ride_legs([route])), [])
        self.assertEqual(transport_ride.script_budget(actor(route).client_catalog, "203621", "dock=23"), 384)
        world = actor(route)
        transport_ride.execute(world, ["203621", "0"])
        view = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(view["status"], "ambiguous_destination_dock")
        self.assertEqual(view["dock_nodes"], [2, 23])
        with patch.object(submarine, "ride", return_value="arrived") as run:
            transport_ride.execute(world, ["203621", "dock=23"])
        self.assertEqual(run.call_args.args[:4], (world, route, route.docks[1], route.docks[3]))

    def test_both_jumps_use_normal_run_speed_and_reach_a_lower_floor(self):
        for start, landing in ((submarine._RAMP, submarine._CAVE_LANDING), (submarine._LEDGE, submarine._FIN)):
            angle, speed, samples = submarine._arc(clear, clear, start, landing, 7.0)
            self.assertLessEqual(speed, 7)
            self.assertGreater(speed, 6.9)
            self.assertGreater(max(p[2] for _, p in samples), start[2] + 1.5)
            duration, actual = samples[-1]
            self.assertLess(math.dist(actual, landing), 0.001)
            self.assertAlmostEqual(speed * duration, math.dist(start[:2], landing[:2]))
            self.assertAlmostEqual(math.cos(angle) * speed * duration, landing[0] - start[0])
            self.assertIsNone(submarine._arc(clear, clear, start, landing, 6.5))

    def test_no_jump_with_missing_floor_or_blocked_headroom(self):
        def blocked(a, b):
            return 0.1 if a[2] > submarine._RAMP[2] + 3 else None
        for hull, cavern in ((blocked, clear), (clear, blocked)):
            self.assertIsNone(submarine._arc(hull, cavern, submarine._RAMP, submarine._CAVE_LANDING, 7))
        self.assertIsNone(submarine._arc(clear, clear, None, submarine._CAVE_LANDING, 7))
        self.assertIsNone(submarine._arc(clear, clear, submarine._RAMP, None, 7))

    def test_does_not_board_until_the_jump_lands(self):
        route = crossing()
        world = actor(route)
        dock = route.docks[-1]
        world.pos = transport_ride._world_point(dock, submarine._LEDGE)
        guid = 0x1FC0000000000013
        arc = submarine._arc(clear, clear, submarine._LEDGE, submarine._FIN, 7)
        moves = []

        def fall(position, heading, elapsed, speed, **opts):
            world.pos = position
            moves.append((world.on_transport, elapsed, opts))

        def attach(transport, *offset):
            self.assertTrue(moves[-1][2]["landed"])
            self.assertLess(math.dist(offset, submarine._FIN), 0.001)
            world.on_transport = True

        world.move_fall.side_effect = fall
        world.board_natural.side_effect = attach
        self.assertIsNone(submarine._jump(world, dock, arc, guid, lambda: False))
        self.assertTrue(moves[0][2]["jump"])
        self.assertFalse(any(m[0] for m in moves))
        self.assertEqual(moves[-1][1], round(arc[2][-1][0] * 1000))
        world.board_natural.assert_called_once()

    def test_server_correction_cancels_attachment(self):
        route = crossing()
        world = actor(route)
        arc = submarine._arc(clear, clear, submarine._LEDGE, submarine._FIN, 7)
        self.assertEqual(submarine._jump(world, route.docks[-1], arc, 19, lambda: True), "jump_interrupted")
        world.board_natural.assert_not_called()
        world.move_fall.assert_called_once()

    def test_jump_from_ramp_releases_transport_after_the_first_packet(self):
        route = crossing()
        world = actor(route)
        dock = route.docks[-1]
        world.on_transport = True
        world.transport_guid = 0x1FC0000000000013
        world.transport_local = (*submarine._RAMP, 0)
        world.pos = transport_ride._world_point(dock, submarine._RAMP)
        moves = []

        def fall(position, heading, elapsed, speed, **opts):
            world.pos = position
            moves.append((world.on_transport, opts))

        world.move_fall.side_effect = fall
        arc = submarine._arc(clear, clear, submarine._RAMP, submarine._CAVE_LANDING, 7)
        self.assertIsNone(submarine._jump(world, dock, arc, world.transport_guid, lambda: False))
        self.assertTrue(moves[0][0])
        self.assertFalse(any(aboard for aboard, opts in moves[1:]))
        self.assertTrue(moves[-1][1]["landed"])
        self.assertIsNone(world.transport_guid)
        world.move_stop.assert_called_once()

    def test_short_timeout_does_not_leave_the_pier(self):
        route = crossing()
        world = actor(route)
        origin, target = route.docks[1], route.docks[-1]
        world.pos = transport_ride._world_point(origin, submarine._SHIP)
        voyage = submarine._Voyage(world, route, target, 50, Mock())
        with patch.object(submarine.time, "monotonic", return_value=2.0), \
                patch.object(transport_ride, "_phase", return_value=(25_000, "19")):
            self.assertEqual(voyage.wait_at_pier(origin, [submarine._BOARD]), "insufficient_time_for_voyage")
        world.board_natural.assert_not_called()
        world.move_forward.assert_not_called()

    def test_no_swim_if_there_is_no_water_or_character_is_on_wrong_deck(self):
        route = crossing()
        world = actor(route)
        world.leave_transport_natural = Mock()
        world.transport_local = (*submarine._RAMP, 0)
        exit_args = (world, Mock(), clear, route.docks[1], 100)
        self.assertEqual(submarine._water_exit(*exit_args), "boarding_position_unconfirmed")
        world.transport_local = (*submarine._FIN, 0)
        with patch.object(submarine.swimming, "path_status", return_value="water_path_unavailable"):
            self.assertEqual(submarine._water_exit(*exit_args), "water_path_unavailable")
        world.leave_transport_natural.assert_not_called()

    def test_no_travel_without_models_or_normal_running_speed(self):
        route = crossing()
        world = actor(route)
        for data, error in ((None, "submarine_data_unavailable"), (Mock(), "running_speed_required")):
            world.play.run_speed = lambda: 5
            with patch.object(submarine.flight_route, "model_data", return_value=data):
                transport_ride.execute(world, ["203621", "dock=23"])
            self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], error)
        world.move_fall.assert_not_called()
        world.board_natural.assert_not_called()

    def test_only_the_expected_transport_teleport_can_resume_a_voyage(self):
        route = crossing()
        world = actor(route)
        guid = 0x1FC0000000000013
        world.on_transport = True
        world.transport_guid = guid
        world.transport_local = (*submarine._RAMP, 0)
        target = route.docks[-1]
        expected = transport_ride._world_point(target, submarine._RAMP)
        voyage = submarine._Voyage(world, route, target, 100, Mock())
        arrival = {"kind": "same_map", "map_id": 0, "transport_guid": guid, "position": expected}
        world.play.pos_corrected += 1
        for modified in ({"transport_guid": guid + 1}, {"position": (0, 0, 0)}, {"kind": "cross_map"}):
            world.play.teleport_arrival = dict(arrival, **modified)
            voyage._sync_passenger(None)
            self.assertTrue(voyage.changed())
        world.play.teleport_arrival = arrival
        voyage._sync_passenger(arrival)
        self.assertTrue(voyage.changed())
        voyage._sync_passenger(None)
        self.assertFalse(voyage.changed())

    def test_schedule_distinguishes_the_ship_plank_from_the_water_exit(self):
        route = crossing()
        result, = transports.snapshot(actor(route), [route], 203621)
        pause, ship, deep, cave = result["docks"]
        self.assertNotIn("boarding_position", pause)
        self.assertNotIn("exit_position", deep)
        self.assertEqual(ship["boarding_position"], transport_ride._world_point(route.docks[1], submarine._SHIP))
        self.assertEqual(ship["exit_position"], transport_ride._world_point(route.docks[1], submarine._WATER))
        self.assertNotEqual(ship["boarding_position"], ship["exit_position"])
        self.assertEqual(cave["boarding_position"], cave["exit_position"])
        self.assertNotEqual(cave["anchor"], cave["boarding_position"])

    def test_resume_on_wrong_deck_fails_before_waiting(self):
        route = crossing()
        world = actor(route)
        world.on_transport = True
        world.transport_guid = 0x1FC0000000000013
        world.transport_local = (*submarine._RAMP, 0.0)
        with patch.object(submarine.flight_route, "model_data", return_value=Mock()):
            transport_ride.execute(world, ["203621", "dock=2"])
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "boarding_position_unconfirmed")
        world.pump.assert_not_called()

    def test_cavern_approach_reaches_the_sloping_floor_without_extra_mesh_lift(self):
        route = crossing()
        dock = route.docks[-1]
        world = actor(route)
        voyage = submarine._Voyage(world, route, route.docks[1], 5, Mock())
        voyage.launch = submarine._LEDGE

        def floor(a, b):
            z = 1.35 + (a[1] - 25.37) * 0.23
            return a[2] - z if a[2] > z >= b[2] else None

        def walk(goal, *args, pathfinder, **kwargs):
            points, status = pathfinder(world.pos, goal())
            world.pos = points[-1]
            return status

        voyage.cavern = floor
        world.play.walk_to = walk
        handoff = transport_ride._world_point(dock, (1.3, 27.75, 2.365))
        world.play.nav_path = Mock(return_value=([handoff], "ok"))
        for start in ((1.30, 45, 9.09), (1.30, 30, 3.85)):
            world.pos = transport_ride._world_point(dock, start)
            steps = voyage.cave_steps(dock, start)
            self.assertLess(math.dist(steps[-1], submarine._LEDGE), 0.02)
            self.assertEqual(world.play.nav_path.call_args.kwargs, {"allow_partial": False, "z_lift": 0.0})
        self.assertEqual(world.play.nav_path.call_count, 2)
