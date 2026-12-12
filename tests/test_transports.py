import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import transport_ride, transports
from wowcli.transport_data import (
    Dock, PathNode, Route, _local_routes, _orgrimmar_docks, _rest_windows, _schedule, _undercity_docks,
    build_track, load_routes,
)


def node(index, map_id, x, flags=0, delay=0):
    return PathNode(index, map_id, (x, 0.0, 0.0), flags, delay)


class TransportScheduleTests(unittest.TestCase):
    def test_patrol_uses_a_speed_reference_without_a_dock_or_a_pause(self):
        nodes = [node(0, 0, -20), node(1, 0, 0, delay=15), node(2, 0, 20),
                 node(3, 0, 40), node(4, 0, 60)]
        period, docks = _schedule(nodes, 10, 2)
        self.assertGreater(period, 0)
        self.assertFalse(docks)
        track = build_track(nodes, 10, 2)
        self.assertEqual(track.timing[0][:2], (0, 0))
        self.assertAlmostEqual(track.pose(1_000)[0][0], 1.0)
        self.assertEqual(track.pose(period + 1_000), track.pose(1_000))
        self.assertEqual(_schedule([], 10, 2), (0, ()))

    def test_patrol_requires_the_known_template_path_model_and_map(self):
        row = dict(spawn_id=15, entry=207227, name="Krazzworks", ship_name="Zeppelin",
                   path_id=2600, display_id=3031, speed=15, acceleration=8)
        paths = [dict(row, **change) for change in ({}, {"path_id": 20}, {"entry": 1}, {"display_id": 1})]
        nodes = [node(i, 0, i * 25) for i in range(5)]
        with TemporaryDirectory() as folder:
            path = Path(folder) / "travel-transports.json"
            path.write_text(json.dumps({"routes": paths}), encoding="utf-8")
            with patch("wowcli.transport_data.path_nodes", return_value={2600: nodes, 20: nodes}):
                route, = load_routes(path, None)
            with patch("wowcli.transport_data.path_nodes", return_value={2600: [node(i, 1, i) for i in range(5)]}):
                self.assertEqual(load_routes(path, None), ())
        self.assertEqual((route.entry, route.display_id, route.patrol_map), (207227, 3031, 0))
        self.assertEqual(route.track.period_ms, route.period_ms)
        self.assertFalse(list(transport_ride.ride_legs([route])))

    def test_patrol_observation_map_filter_and_passenger_projection(self):
        track = build_track([node(i, 646, 10 * i) for i in range(6)], 7, 10)
        route = Route(24, 204018, "Patrol", "Ship", 8254, track.period_ms, (), track=track, patrol_map=646)
        play = SimpleNamespace(objs={}, vehicle=None)
        world = SimpleNamespace(map_id=0, play=play, client_catalog=SimpleNamespace(transport_routes=[route]))
        self.assertFalse(transports.snapshot(world, [route]))
        row, = transports.snapshot(world, [route], route.entry)
        self.assertEqual(row["observation"], {"status": "unobserved"})
        self.assertTrue(row["continuous"])
        self.assertEqual((row["map_id"], row["docks"]), (646, []))
        boat = SimpleNamespace(kind="go", guid=0x1FC0000000000018, entry=route.entry, pos=(10, 0, 0),
                               transport_progress=(0, 100.0))
        play.objs[boat.guid] = boat
        world.on_transport, world.transport_guid, world.transport_local = True, boat.guid, (0, 0, 0)
        with patch.object(transports.time, "monotonic", return_value=101.0):
            self.assertIsNone(transports.passenger_frame(world))
            world.map_id = 646
            observed = transports.snapshot(world, [route])[0]["observation"]
            self.assertIsNone(observed["sample_dock_node"])
            self.assertEqual(observed["sample_position"], boat.pos)
            self.assertEqual(observed["estimated_position"], track.pose(1_000)[0])
            self.assertEqual(observed["estimated_map_id"], 646)
            self.assertEqual(transports.passenger_frame(world).guid, boat.guid)

    def test_track_pose_respects_dwell_acceleration_and_cycle(self):
        nodes = [node(0, 628, -20), node(1, 628, 0, 2, 2), node(2, 628, 20),
                 node(3, 628, 40, 2, 3), node(4, 628, 60)]
        track = build_track(nodes, 10, 2)
        self.assertEqual(track.pose(1_999), ((0.0, 0.0, 0.0), math.pi))
        position, heading = track.pose(3_000)
        self.assertAlmostEqual(position[0], 1.0)
        self.assertAlmostEqual(heading, math.pi)
        self.assertEqual(track.pose(track.period_ms + 3_000), track.pose(3_000))

    def test_heading_tracks_the_tangent_while_turning_away_from_the_dock(self):
        # Sister Mercy, around the stop at Stairway to Mercy. The bow faces
        # opposite to the direction of travel, including between keyframes.
        points = [(125.56, -3513.69), (81.62, -3673.60), (-3.95, -3699.11),
                  (-123.08, -3773.78), (-215.77, -3952.29)]
        nodes = [PathNode(i, 571, (x, y, 0.65), 2 if i in (1, 3) else 0, 60 if i in (1, 3) else 0)
                 for i, (x, y) in enumerate(points)]
        track = build_track(nodes, 20, 1)
        for t in (65_000, 70_000, 74_000, 78_000):
            (x0, y0, _), _ = track.pose(t - 1)
            (x1, y1, _), _ = track.pose(t + 1)
            _, heading = track.pose(t)
            expected = math.atan2(y0 - y1, x0 - x1)
            self.assertAlmostEqual(math.remainder(heading - expected, math.tau), 0, places=5)

    def test_phase_respects_ready_state_and_wraps_while_active(self):
        period = 100_000
        sample = (32768, 10)
        held = transports.phase_from_fields(sample, 1, period, 20)
        self.assertAlmostEqual(held, 50_000.76, places=2)
        self.assertAlmostEqual(transports.phase_from_fields(sample, 0, period, 65), held - 45_000)
        self.assertIsNone(transports.phase_from_fields(sample, 25, period, 65))
        self.assertIsNone(transports.phase_from_fields(None, 0, period, 65))

    def test_route_joins_stop_times_across_splines(self):
        nodes = [
            node(0, 1, -1), node(1, 1, 0, 2, 60), node(2, 1, 10), node(3, 1, 11, 1),
            node(4, 0, 99), node(5, 0, 100, 2, 60), node(6, 0, 110), node(7, 0, 111),
        ]
        period, docks = _schedule(nodes, 10, 2)
        self.assertEqual([dock.node.index for dock in docks], [1, 5])
        self.assertEqual(docks[0].arrival_ms, 0)
        self.assertEqual(docks[0].departure_ms, 60_000)
        self.assertGreater(docks[1].arrival_ms, 60_000)
        self.assertEqual(docks[1].departure_ms - docks[1].arrival_ms, 60_000)
        self.assertGreater(period, docks[1].departure_ms)

    def test_bravery_uses_the_actual_docks_with_a_legacy_export(self):
        ship = {"spawn_id": 6, "entry": 176310, "name": "Menethil Harbor and Auberdine",
                "ship_name": "Ship (The Bravery)", "display_id": 3015,
                "path_id": 967, "speed": 30, "acceleration": 1}
        docks = (
            Dock(node(5, 0, -8650.7, 2, 60), 29_120, 89_120, 3.56),
            Dock(node(16, 1, 8162.6, 2, 60), 145_467, 205_467, 4.48),
        )
        with TemporaryDirectory() as folder:
            path = Path(folder) / "travel-transports.json"
            path.write_text(json.dumps({"routes": [ship]}), encoding="utf-8")
            table = SimpleNamespace(fields=11, records={})
            with patch("wowcli.transport_data._schedule", return_value=(235_720, docks)):
                route, = load_routes(path, table)
        self.assertEqual(route.name, "Stormwind Harbor and Rut'theran Village")
        outbound, returning = transport_ride.cross_map_legs([route])
        for leg, source_map, target_map, origin, target in (
            (outbound, 0, 1, 5, 16), (returning, 1, 0, 16, 5),
        ):
            self.assertEqual((leg.source_map, leg.target_map), (source_map, target_map))
            self.assertEqual((leg.origin.node.index, leg.target.node.index), (origin, target))

    def test_dock_eta_keeps_the_raw_server_sample_separate(self):
        origin = Dock(node(6, 1, 8.0, 2, 60), 20_000, 80_000, 0.0)
        destination = Dock(node(16, 0, 20.0, 2, 60), 120_000, 180_000, 0.0)
        route = Route(7, 20808, "Ratchet and Booty Bay", "The Maiden's Fancy", 3015, 210_000, (origin, destination))
        boat = SimpleNamespace(guid=0x1FC0000000000007, kind="go", entry=20808, pos=origin.node.position,
                               transport_progress=(255_000, 100.0))
        world = SimpleNamespace(map_id=1, play=SimpleNamespace(objs={boat.guid: boat}))
        with patch.object(transports.time, "monotonic", return_value=102.5):
            result, = transports.snapshot(world, [route], entry=20808)
        self.assertEqual(result["observation"]["sample_progress_ms"], 255_000)
        self.assertEqual(result["observation"]["sample_dock_node"], 6)
        self.assertEqual(result["observation"]["estimated_progress_ms"], 47_500)
        self.assertEqual(result["docks"][0]["estimated_departure_seconds"], 32.5)
        self.assertEqual(result["docks"][1]["estimated_eta_seconds"], 72.5)

        # A schedule alone supplies no observation or countdown.
        world.play.objs.clear()
        result, = transports.snapshot(world, [route])
        self.assertEqual(result["observation"], {"status": "unobserved"})
        self.assertNotIn("estimated_eta_seconds", result["docks"][0])

    def test_tram_uses_animation_stops_and_matches_runtime_guid_by_entry(self):
        car = {"entry": 218204, "spawn_id": 5866, "ship_name": "Doodad_SubwayCar09",
               "display_id": 3831, "origin": [4.5, 8.5, 7.0], "orientation": 1.5708}
        frames = [(218204, t, 0, y, z) for t, y, z in (
            (0, 0.0, 0.0), (433, 0.0, 0.0), (59067, -2482.0, 0.2),
            (71167, -2482.0, 0.2), (129800, 0.0, 0.0), (143333, 0.0, 0.0),
        )]
        animation = SimpleNamespace(fields=7, records=dict(enumerate(frames)),
                                    number=lambda record, column: record[column - 1],
                                    float=lambda record, column: record[column - 1])
        with TemporaryDirectory() as folder:
            path = Path(folder) / "travel-transports.json"
            path.write_text(json.dumps({"routes": [], "local_routes": [car]}), encoding="utf-8")
            route, = load_routes(path, SimpleNamespace(fields=11, records={}), animation)
        self.assertEqual(route.period_ms, 143333)
        ironforge, stormwind = route.docks
        self.assertEqual((ironforge.station, ironforge.node.position), ("Ironforge", (4.5, 8.5, 7.0)))
        self.assertEqual((stormwind.station, stormwind.node.position), ("Stormwind", (4.5, 2490.5, 7.2)))
        self.assertEqual(len(list(transport_ride.ride_legs([route]))), 2)
        self.assertEqual(list(transport_ride.cross_map_legs([route])), [])
        car_object = SimpleNamespace(guid=0x1FC0000000000AAA, kind="go", entry=218204,
                                     pos=ironforge.node.position, transport_progress=(61000, 100.0))
        world = SimpleNamespace(map_id=369, play=SimpleNamespace(objs={car_object.guid: car_object}))
        result = transports._observation(world, route, 102.0)
        self.assertEqual(result["sample_dock_node"], 1)
        self.assertEqual(result["estimated_progress_ms"], 63000)

    def test_elevator_gate_limits_the_dock_window_across_the_cycle_seam(self):
        period = 16667
        low, high = (0, 0, 0), (0, 0, 96.5)
        platform = [(0, low), (3500, low), (7000, high), (11833, high),
                    (15167, low), (16667, low)]
        animations = {20657: {0: low, 3333: low, 3500: (0, 0, -8), 14833: (0, 0, -8),
                              15000: low, 16667: low},
                      20656: {0: low, 7000: low, 7167: (0, 0, 4.65), 11500: (0, 0, 4.65),
                              11667: low, 16667: low}}
        row = {"entry": 20655, "origin": (1544, 240, -40.78), "orientation": 0}
        lower, upper = _undercity_docks(row, _rest_windows(platform, period), animations, period)
        self.assertEqual((lower.arrival_ms, lower.departure_ms), (15167, 20000))
        self.assertEqual((upper.arrival_ms, upper.departure_ms), (7167, 11500))
        self.assertEqual(lower.remaining_ms(2000, period), 1333)
        self.assertEqual(lower.remaining_ms(3400, period), 0)
        route = Route(187479, 20655, "Undercity Elevator", "Undervator", 455, period, (lower, upper), local=True)
        world = SimpleNamespace(map_id=0, play=SimpleNamespace(pending_worldport=None))
        with patch.object(transport_ride, "_phase", return_value=(2000, "42")):
            self.assertEqual(transport_ride._docked(world, route, lower, minimum=1.0), 42)
            self.assertIsNone(transport_ride._docked(world, route, lower, minimum=1.4))

    def test_orgrimmar_elevator_uses_the_level_landing_window(self):
        zero = (0, 0, 0)
        upper = (0, 0, 66.9)
        below_landing = (0, 0, -0.33)
        period = 33333
        sequence = [(0, zero), (2133, zero), (13967, upper), (19133, upper),
                    (30800, below_landing), (period, below_landing)]
        row = {"entry": 206610, "origin": (1755.31, -4396.6, 42.35), "orientation": 3.74}
        lower, upper = _orgrimmar_docks(row, _rest_windows(sequence, period))
        self.assertEqual((lower.arrival_ms, lower.departure_ms), (0, 2133))
        self.assertEqual(lower.node.position, row["origin"])
        self.assertEqual(lower.remaining_ms(33000, period), 0)
        self.assertEqual((upper.arrival_ms, upper.departure_ms), (13967, 19133))

    def test_thunder_bluff_elevator_dock_order_follows_height(self):
        records = {index: (index, 4170, frame, 0.0, 0.0, offset)
                   for index, (frame, offset) in enumerate(((0, 0), (5000, 0), (15000, -61.244),
                                                            (20000, -61.244), (30033, 0)))}
        table = SimpleNamespace(fields=7, records=records, number=lambda row, column: row[column],
                                float=lambda row, column: row[column])
        row = {"spawn_id": 187469, "entry": 4170, "ship_name": "Mesa Elevator",
               "display_id": 360, "origin": (-1286.24, 189.72, 130.08), "orientation": 5.20981}
        route, = _local_routes([row], table)
        lower, upper = route.docks
        self.assertEqual((route.period_ms, lower.station, upper.station), (30033, "Mulgore", "Thunder Bluff"))
        self.assertEqual((lower.arrival_ms, lower.departure_ms), (15000, 20000))
        self.assertAlmostEqual(lower.node.position[2], 68.836)
        self.assertEqual((upper.arrival_ms, upper.departure_ms), (0, 5000))
        self.assertEqual(upper.node.position, row["origin"])
