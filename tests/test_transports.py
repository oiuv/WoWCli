import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import transport_ride, transports
from wowcli.transport_data import Dock, PathNode, Route, _schedule, load_routes


def node(index, map_id, x, flags=0, delay=0):
    return PathNode(index, map_id, (x, 0.0, 0.0), flags, delay)


class TransportScheduleTests(unittest.TestCase):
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
