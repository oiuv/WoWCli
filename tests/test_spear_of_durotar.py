import json
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import mounts, spear_of_durotar as spear, transport_ride as rides, transports
from wowcli.transport_data import DUROTAR_DECK, Dock, PathNode, Route, SPEAR_OF_DUROTAR


GUID = 0x1FC000000000000C


class SpearTests(unittest.TestCase):
    def setUp(self):
        self.pier = Dock(PathNode(15, 1, (2668., -6172., 157.), 2, 40), 38790, 78790, 1.56, "Azshara")
        self.stop = Dock(PathNode(119, 0, (-3931., -6781., 248.), 2, 50), 484100, 534100, 2.15, "Air")
        track = SimpleNamespace(pose=lambda t: (self.stop.node.position, self.stop.orientation), map_at=lambda t: 0)
        self.route = Route(12, SPEAR_OF_DUROTAR, "Spear", "", 7546, 534100, (self.pier, self.stop), track=track)
        go = SimpleNamespace(kind="go", guid=GUID, entry=SPEAR_OF_DUROTAR, pos=self.stop.node.position,
                             transport_progress=(470000, time.monotonic()))
        play = SimpleNamespace(is_dead=lambda: False, on_taxi=lambda: False, rooted=False, vehicle=False,
                               pending_worldport=None, objs={GUID: go}, me=lambda: SimpleNamespace(unit_flags=0))
        self.world = SimpleNamespace(play=play, map_id=1, char_race=2, pos=self.pier.node.position,
                                     on_transport=False, transport_guid=None, transport_local=None,
                                     client_catalog=SimpleNamespace(transport_routes=[self.route]), emit=Mock())

    def run_trip(self, selector):
        rides.execute(self.world, ["203626", selector])
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def aboard(self):
        self.world.on_transport = True
        self.world.transport_guid = GUID
        self.world.transport_local = (*DUROTAR_DECK, 0.)

    def test_schedule_does_not_offer_a_ground_arrival_over_water(self):
        self.assertEqual(list(rides.ride_legs([self.route])), [])
        report, = transports.snapshot(self.world, [self.route])
        self.assertIn("boarding_position", report["docks"][0])
        self.assertEqual(report["docks"][1]["exit_method"], "flying_mount")
        self.assertNotIn("exit_position", report["docks"][1])
        self.assertEqual(rides.script_budget(self.world.client_catalog, "203626", "0"), 970)
        self.assertEqual(self.run_trip("dock=27")["status"], "destination_dock_unavailable")
        self.assertEqual(self.run_trip("depart")["status"], "passenger_unconfirmed")
        self.world.char_race = 1
        self.assertEqual(self.run_trip("board")["status"], "wrong_faction")

    def test_highlands_approach_requires_an_actual_passenger_and_flight_permission_to_depart(self):
        self.aboard()
        self.assertFalse(transports.passenger_fields(self.world))
        self.assertEqual(self.run_trip("depart")["status"], "not_in_highlands")
        self.world.map_id = 0
        self.assertEqual(self.run_trip("dock=119")["status"], "destination_dock_unavailable")
        result = self.run_trip("0")
        self.assertEqual(result["status"], "approaching_highlands")
        self.assertEqual(result["exit_in_seconds"], 0)
        self.assertEqual(result["transport_guid"], str(GUID))
        self.assertEqual(self.run_trip("depart")["status"], "not_mounted")
        self.world.play.me = lambda: SimpleNamespace(unit_flags=mounts.UNIT_FLAG_MOUNT)
        self.world.play.flight = SimpleNamespace(authorized=False)
        self.assertEqual(self.run_trip("depart")["status"], "flight_unavailable")
        self.assertTrue(self.world.on_transport)

    def test_does_not_board_twice_and_walks_off_only_at_the_tower(self):
        with patch.object(rides, "_board", return_value="boarded") as board:
            self.assertEqual(self.run_trip("board")["status"], "boarded")
            self.aboard()
            self.assertEqual(self.run_trip("board")["status"], "boarded")
            board.assert_called_once()
        self.world.map_id = 0
        with patch.object(rides, "_step_off", return_value="arrived") as leave:
            self.assertEqual(self.run_trip("1")["status"], "arrived")
            self.assertEqual(leave.call_args.args[2], self.pier)

    def test_last_stop_is_a_map_transfer_even_during_the_listed_dwell(self):
        self.aboard()
        self.world.map_id = 0
        self.world.play.objs[GUID].transport_progress = (485000, time.monotonic())
        self.assertEqual(self.run_trip("0")["status"], "departure_window_missed")
        self.world.play.objs[GUID].transport_progress = (335000, time.monotonic())
        self.world.pump = lambda _: setattr(self.world, "map_id", 1)
        self.assertEqual(self.run_trip("0")["status"], "departure_window_missed")
        self.assertTrue(self.world.on_transport)

    def test_cannot_depart_through_a_blocked_hull(self):
        self.aboard()
        self.world.map_id = 0
        self.world.char_guid = 1
        self.world._mguid = lambda: 1
        self.world.play.me = lambda: SimpleNamespace(unit_flags=mounts.UNIT_FLAG_MOUNT)
        self.world.play.flight = SimpleNamespace(authorized=True, speed=26.6)
        with patch.object(spear.flight_route, "model_data", return_value=Mock()):
            self.assertEqual(self.run_trip("depart")["status"], "departure_path_unavailable")
        self.assertTrue(self.world.on_transport)
