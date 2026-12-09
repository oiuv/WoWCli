from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import transports
from wowcli.transport_data import Dock, PathNode, Route, _schedule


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
