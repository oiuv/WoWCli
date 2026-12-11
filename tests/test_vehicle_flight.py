"""Regression checks for native mover permissions and paced vehicle flight."""

import math
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import flying_mount as flight, vehicle_flight


DRAKE = 0xF130006C6B000011


class VehicleFlightTests(unittest.TestCase):
    def setUp(self):
        self.drake = cli.TrackedObject(DRAKE, 3)
        self.drake.pos = (100.0, 20.0, 10.0)
        self.drake.speeds["flight"] = 7.0
        self.world = SimpleNamespace(char_guid=1, move_guid=DRAKE, map_id=578, pos=self.drake.pos,
                                     orientation=0.0, on_transport=False, flight_packet=Mock(),
                                     move_stop=Mock())
        self.world.play = cli.PlayState(self.world)
        self.world.play.objs[DRAKE] = self.drake
        self.world.play.vehicle = True
        self.world.play.vehicle_guid = self.world.play.vehicle_control_guid = DRAKE
        self.world.play.vehicle_seat = 0
        self.state = self.world.play.vehicle_flight

    def test_spline_permission_and_speed_apply_to_the_observed_mover(self):
        play = self.world.play
        play._on_packet(vehicle_flight.SPLINE_SET_FLYING, bytes.fromhex("9b6df0106a31"))
        self.assertTrue(self.state.snapshot(self.world)["flight_authorized"])
        play._on_packet(vehicle_flight.SPLINE_SET_FLIGHT_SPEED,
                        struct.pack("<f", 12.5) + bytes.fromhex("7510316df06a"))
        self.assertEqual(self.state.snapshot(self.world)["flight_speed_yards_per_second"], 12.5)

        self.state.airborne_guid = DRAKE
        play._on_packet(vehicle_flight.SPLINE_UNSET_FLYING, bytes.fromhex("2f6d3110f06a"))
        self.assertFalse(self.state.snapshot(self.world)["airborne"])
        self.assertFalse(self.state.snapshot(self.world)["flight_authorized"])
        self.world.flight_packet.assert_not_called()

    def test_command_requires_confirmed_control_and_flight_permission(self):
        destination = (103.0, 24.0, 22.0)
        self.world.play.vehicle_control_guid = None
        self.assertEqual(self.state._fly(self.world, destination, 8, None, None), {"status": "not_driver"})
        self.world.play.vehicle_control_guid = DRAKE
        self.assertEqual(self.state._fly(self.world, destination, 8, None, None), {"status": "flight_unavailable"})
        self.world.flight_packet.assert_not_called()

    def test_driver_moves_in_three_axes_at_the_observed_speed(self):
        origin = self.drake.pos
        goal = (103.0, 24.0, 22.0)
        collision = Mock()
        terrain = SimpleNamespace(default_data_dir=lambda: "data")
        self.drake.movement_flags = flight.CAN_FLY
        phases = []
        intervals = []

        def move(point, heading, *, start=False, pitch=None):
            phases.append((point, heading, start, pitch))
            self.world.pos, self.world.orientation = point, heading

        self.world.move_forward = move
        self.world.pump = intervals.append
        with patch.object(vehicle_flight, "_clearance", return_value=None) as clear:
            result = self.state._fly(self.world, goal, 8, terrain, collision)

        self.assertEqual(result, {"status": "arrived"})
        clear.assert_called_once_with("data", collision, 578, origin, goal)
        self.assertEqual(phases[0][:3], (origin, math.atan2(4, 3), True))
        self.assertAlmostEqual(phases[0][3], math.atan2(12, 5))
        self.assertEqual(phases[-1][0], goal)
        self.assertAlmostEqual(sum(intervals), math.dist(origin, goal) / 7)
        self.world.flight_packet.assert_called_once_with(
            flight.SET_FLY, flight.packets.SET_FLY_FIELDS, flags=flight.CAN_FLY | flight.FLYING, mover=DRAKE)
        self.world.move_stop.assert_called_once_with()
