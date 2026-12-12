import json
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import quest_transport, swimming, transport_ride
from wowcli.transport_data import Dock, PathNode, Route


class TransportRideTests(unittest.TestCase):
    def test_regular_worldport_adopts_the_server_passenger_offset(self):
        world = SimpleNamespace(on_transport=False, transport_guid=None, transport_local=None)
        guid = 0x1FC0000000000007
        transport_ride.observe_self(world, {"transport": guid, "transport_seat": -1,
                                            "transport_local": (-3.0, 0.0, 6.1, 0.5)})
        self.assertTrue(world.on_transport)
        self.assertEqual(world.transport_guid, guid)
        self.assertEqual(world.transport_local, (-3.0, 0.0, 6.1, 0.5))
        transport_ride.observe_self(world, {"transport": 0})
        self.assertFalse(world.on_transport)
        self.assertIsNone(world.transport_local)

    def test_transforms_use_ship_orientation_and_height(self):
        dock = Dock(PathNode(6, 1, (10.0, 20.0, 4.0), 2, 60), 0, 60_000, 1.7)
        local = (-3.0, 12.8, 5.8)
        point = transport_ride._world_point(dock, local)
        returned = transport_ride._local_point(dock, point)
        for a, b in zip(local, returned):
            self.assertAlmostEqual(a, b)

    def test_crossing_keeps_the_passenger_offset_at_each_step(self):
        class Walker:
            pos = (100.0, 200.0, 6.0)
            on_transport = False
            transport_local = None

            def move_forward(self, position, orientation, *, start=False):
                self.pos = position
                if not start and self.on_transport:
                    observed_offsets.append(self.transport_local[:3])

            def move_stop(self):
                pass

            def pump(self, seconds):
                elapsed.append(seconds)

        world = Walker()
        dock = Dock(PathNode(6, 1, (100.0, 200.0, 0.0), 2, 60), 0, 60_000, 0.0)
        observed_offsets, elapsed = [], []

        def attach():
            world.on_transport = True

        self.assertTrue(transport_ride._walk_segments(world, dock,
                        [(100.0, 201.0, 6.0), (100.0, 204.0, 6.0)], 3.5, lambda: True, (0, attach)))
        self.assertEqual(observed_offsets[-1], (0.0, 4.0, 6.0))
        self.assertGreater(len(observed_offsets), 1)
        self.assertAlmostEqual(sum(elapsed), 4 / 3.5)


    def test_server_root_keeps_character_on_land(self):
        origin = Dock(PathNode(4, 1, (0.0, 0.0, 150.0), 2, 60), 20_000, 80_000, 0.0)
        target = Dock(PathNode(19, 0, (0.0, 0.0, 110.0), 2, 60), 160_000, 220_000, 0.0)
        route = Route(4, 164871, "Orgrimmar and Undercity", "The Thundercaller", 3031, 250_000, (origin, target))
        play = SimpleNamespace(rooted=True, run_speed=lambda: 7.0, walk_to=Mock(), _wait=Mock(return_value=False))
        world = SimpleNamespace(play=play, pos=(0.0, 0.0, 130.0), map_id=1, emit=Mock())
        result = transport_ride.ride(world, route, origin, target, time.monotonic() + 10)
        self.assertEqual(result, "movement_locked")
        play.walk_to.assert_not_called()
        play._wait.assert_called_once()

        def trapped(*args, **kwargs):
            play.rooted = True
            return "stuck"

        play.rooted = False
        play.walk_to.side_effect = trapped
        self.assertEqual(transport_ride.ride(world, route, origin, target, time.monotonic() + 60), "movement_locked")
        play.walk_to.assert_called_once()

    def test_same_map_route_selects_a_dock_and_reserves_the_voyage_time(self):
        bluff = Dock(PathNode(4, 1, (-1026.0, 376.0, 150.0), 2, 60), 40_192, 100_192, 0.13)
        orgrimmar = Dock(PathNode(27, 1, (1724.0, -4238.0, 151.0), 2, 60), 347_605, 407_605, 0.76)
        route = Route(10, 190549, "Orgrimmar and Thunder Bluff", "The Zephyr", 3031, 598_857, (bluff, orgrimmar))
        play = SimpleNamespace(pending_worldport=None, is_dead=lambda: False, on_taxi=lambda: False, vehicle=False)
        catalog = SimpleNamespace(transport_routes=(route,))
        world = SimpleNamespace(play=play, map_id=1, pos=orgrimmar.node.position, on_transport=False,
                                transport_guid=None, client_catalog=catalog, emit=Mock())

        with patch.object(transport_ride, "ride", return_value="arrived") as ride:
            transport_ride.execute(world, ["190549", "1"])
            self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["dock_nodes"], [4, 27])
            ride.assert_not_called()
            transport_ride.execute(world, ["190549", "dock=4"])

        self.assertEqual(ride.call_args.args[:4], (world, route, orgrimmar, bluff))
        data = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((data["departure_node"], data["arrival_node"], data["timeout_seconds"]), (27, 4, 861))

        from wowcli.cli import _session_budget
        args = SimpleNamespace(hold=0, max_session=0)
        self.assertEqual(_session_budget(args, ["transport-take 190549 dock=4"], catalog), 925)

    def westguard(self):
        start = Dock(PathNode(1, 571, (1414., -3091., 183.5), 2, 60), 0, 60_000, 2.38, "Departure")
        end = Dock(PathNode(24, 571, start.node.position, 2, 60), 423_414, 483_414, 2.16, "Return")
        route = Route(30, 186371, "Stolen Zeppelin", "Zeppelin", 3031, 483_414, (start, end), track=Mock())
        play = SimpleNamespace(pending_worldport=None, is_dead=lambda: False, on_taxi=lambda: False, vehicle=False)
        world = SimpleNamespace(play=play, map_id=571, pos=transport_ride._world_point(end, (-6, 1.5, -17.403)),
                                on_transport=False, transport_guid=None, emit=Mock(),
                                client_catalog=SimpleNamespace(transport_routes=(route,)))
        return world, route, start, end

    def test_westguard_loop_always_departs_from_outbound_stop(self):
        world, route, start, end = self.westguard()
        self.assertFalse(list(transport_ride.ride_legs([route])))
        self.assertEqual(transport_ride.script_budget(world.client_catalog, "186371", "571"), 877)
        with patch.object(transport_ride, "ride", return_value="arrived") as ride:
            transport_ride.execute(world, ["186371", "dock=1"])
            ride.assert_not_called()
            for selector in ("571", "dock=24"):
                transport_ride.execute(world, ["186371", selector])
                self.assertEqual(ride.call_args.args[:4], (world, route, start, end))
                data = json.loads(world.emit.call_args.kwargs["data"])
                self.assertEqual((data["departure_node"], data["arrival_node"], data["timeout_seconds"]), (1, 24, 877))

    def test_westguard_board_returns_control_and_resumes_at_the_return_stop(self):
        world, route, start, end = self.westguard()
        with patch.object(transport_ride, "_board", return_value="boarded") as board:
            transport_ride.execute(world, ["186371", "board"])
            self.assertEqual(board.call_args.args[:4], (world, route, start, None))
            self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "boarded")
            world.on_transport = True
            world.transport_guid = 0x1FC000000000001E
            world.transport_local = (-6, -0.9, -17.67, 0)
            world.play.objs = {}
            transport_ride.execute(world, ["186371", "board"])
            board.assert_called_once()
        with patch.object(transport_ride, "_step_off", return_value="arrived") as leave:
            transport_ride.execute(world, ["186371", "dock=24"])
            self.assertEqual(leave.call_args.args[:3], (world, route, end))

    def test_westguard_rejects_unknown_ship_and_map(self):
        from dataclasses import replace
        world, route, start, end = self.westguard()
        for bad in (replace(route, display_id=7546), replace(route, track=None), replace(route, docks=(end, start))):
            self.assertFalse(transport_ride.usable_docks(bad))
        world.map_id = 0
        with patch.object(transport_ride, "_board") as board:
            transport_ride.execute(world, ["186371", "board"])
            board.assert_not_called()
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "departure_dock_unavailable")

    def test_quest_voyage_confirms_rescue_position_and_quest_completion(self):
        voyage = quest_transport.VOYAGES[14482]
        play = SimpleNamespace(is_dead=lambda: False, pending_worldport=None, teleport_arrival=None)
        world = SimpleNamespace(play=play, on_transport=True, map_id=0, emit=Mock())
        observations = iter([
            (quest_transport.VASHJIR_SPLASH, "complete"),
            (voyage.rescue, "incomplete"),
            (voyage.rescue, "complete"),
        ])
        state = "incomplete"
        play.quest_status = lambda quest: state

        def pump(seconds):
            nonlocal state
            position, state = next(observations)
            world.on_transport = False
            play.teleport_arrival = {"map_id": 0, "position": position, "kind": "same_map"}

        world.pump = Mock(side_effect=pump)
        status = quest_transport.wait_for_rescue(world, voyage, time.monotonic() + 5)
        self.assertEqual(status, "arrived")
        self.assertEqual(world.pump.call_count, 3)
        world.emit.assert_called_once()
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "rescue_started")

    def test_quest_voyage_requires_the_active_quest(self):
        origin = Dock(PathNode(4, 0, (1, 2, 3), 2, 35), 20_000, 55_000, 0.0)
        sea = Dock(PathNode(11, 0, (8, 7, 6), 2, 45), 120_000, 165_000, 0.0)
        route = Route(9, 197195, "Ship to Vashj'ir", "Ship to Vashj'ir", 9534, 320_000, (origin, sea))
        play = SimpleNamespace(pending_worldport=None, is_dead=lambda: False, on_taxi=lambda: False,
                               vehicle=False, quest_status=lambda quest: "none")
        world = SimpleNamespace(play=play, map_id=0, pos=origin.node.position, on_transport=False, emit=Mock(),
                                client_catalog=SimpleNamespace(transport_routes=(route,)))
        self.assertEqual(list(transport_ride.ride_legs([route])), [])
        with patch.object(transport_ride, "_board") as board:
            transport_ride.execute(world, ["197195", "quest=14482"])
        board.assert_not_called()
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["quest_status"]), ("quest_not_in_progress", "none"))

    def test_swim_gangway_keeps_water_flags_through_attachment(self):
        class Swimmer:
            pos = (0.0, 0.0, -8.0)
            on_transport = False
            play = SimpleNamespace(extra_move_flags=0)

            def move_forward(self, point, orientation, *, start=False, pitch=None):
                self.pos = point
                self.assert_swimming()
                self.pitch = pitch

            def move_stop(self):
                self.assert_swimming()

            def pump(self, seconds):
                pass

            def assert_swimming(self):
                if not self.play.extra_move_flags & swimming.SWIMMING:
                    raise AssertionError("gangway movement lost the swimming flag")

        world = Swimmer()
        dock = Dock(PathNode(2, 0, (0, 0, 0), 2, 30), 0, 30_000, 0.0)
        attach = Mock(side_effect=world.assert_swimming)
        self.assertTrue(transport_ride._walk_segments(
            world, dock, ((2.0, 0.0, -7.0),), 4.0, lambda: True, (0, attach), swim=True))
        self.assertGreater(world.pitch, 0)
        self.assertEqual(world.play.extra_move_flags, 0)
        attach.assert_called_once()

    def test_short_ship_stop_allows_time_to_walk_off(self):
        dock = Dock(PathNode(13, 0, (10.0, 20.0, 300.0), 2, 15), 0, 15_000, 0.0)
        route = Route(13, 206329, "Dragonmaw Port and Krazzworks", "Zeppelin", 3031, 205_464, (dock,))
        play = SimpleNamespace(pending_worldport=None, is_dead=lambda: False, run_speed=lambda: 7.0, rooted=False)
        world = SimpleNamespace(play=play, map_id=0, emit=Mock(), leave_transport_natural=Mock(),
                                transport_local=(*transport_ride.TWILIGHT_DECK, 0.0))
        world.pump = Mock(side_effect=AssertionError("The walk fits in the current dock window"))
        gangway = transport_ride.KRAZZWORKS_GANGWAY

        with patch.object(transport_ride, "_phase", return_value=(3_000, "42")), \
                patch.object(transport_ride, "_is_transport", return_value=True), \
                patch.object(transport_ride, "_walk_segments", return_value=True) as walk:
            status = transport_ride._step_off(world, route, dock, gangway, time.monotonic() + 5)

        self.assertEqual(status, "arrived")
        walk.assert_called_once()
        self.assertEqual(walk.call_args.args[2][-1], transport_ride._world_point(dock, gangway.pier))
        world.pump.assert_not_called()
