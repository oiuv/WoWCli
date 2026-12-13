import json
import math
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import knockback


# Arena pipe launches observed on opposite teams in a 5.4.8 skirmish.
EAST = bytes.fromhex("2577644200000000000000c1000000000000803f600a06")
WEST = bytes.fromhex("5cc2584200000000000000c100000000000080bf600c06")

# Thunderstorm hitting a warrior during a duel in Durotar.
STORM = bytes.fromhex("0000f041c0359e3e0000c0c000000000b978733f600006")


class FlatFloor:
    def first_hit(self, map_id, a, b):
        if a[2] > 0 >= b[2]:
            t = a[2] / (a[2] - b[2])
            return SimpleNamespace(point=tuple(x + t * (y - x) for x, y in zip(a, b)))
        return None


class KnockbackTests(unittest.TestCase):
    def test_opposite_launch_directions_and_real_packed_guids(self):
        for packet, player, speed, direction in ((EAST, 0x070000000000000B, 57.11635, 1), (WEST, 0x070000000000000D, 54.1898, -1)):
            launch = knockback.decode(cli.ByteReader(packet))
            self.assertEqual((launch.guid, launch.counter, launch.vertical), (player, 0, -8))
            self.assertAlmostEqual(launch.horizontal, speed, places=4)
            self.assertEqual((launch.sine, launch.cosine), (0, direction))

    def test_malformed_or_incomplete_impulses(self):
        for bad in (EAST + b"!", EAST[:-1], struct.pack("<f", math.nan) + EAST[4:], EAST[:16] + bytes(4) + EAST[20:]):
            with self.subTest(packet=bad), self.assertRaises((ValueError, IndexError, struct.error)):
                knockback.decode(cli.ByteReader(bad))

    def setUp(self):
        self.world = SimpleNamespace(
            char_guid=0x070000000000000B, map_id=617, pos=(0, 2, 10), orientation=2.5, move_guid=None,
            on_transport=False, npc_services=SimpleNamespace(awaiting_taxi_spline=lambda: False),
            _move_ts=lambda: 500, send_packet=Mock(), emit=Mock(), move_fall=Mock(),
        )
        self.play = cli.PlayState(self.world)
        self.world.play = self.play
        clock = patch.object(knockback.time, "monotonic", return_value=100)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def receive(self, packet=EAST, floor=None, data=None):
        terrain = SimpleNamespace(default_data_dir=lambda: data)
        with patch.object(cli, "nav_module", return_value=terrain), \
                patch.object(knockback.flight_route, "model_data", return_value=floor):
            self.play._on_packet(knockback.START, packet)

    def status(self):
        return json.loads(self.world.emit.call_args.kwargs["data"])["status"]

    def test_ack_echoes_counter_and_jump_vector_before_falling_and_landing_once(self):
        self.receive(EAST[:12] + struct.pack("<I", 7) + EAST[16:], FlatFloor())
        opcode, body = self.world.send_packet.call_args.args
        self.assertEqual(opcode, knockback.ACK)
        self.assertEqual(struct.unpack_from("<Ifff", body), (7, 0, 10, 2))
        horizontal, sine, cosine, vertical, ms, timestamp, facing = struct.unpack_from("<ffffIIf", body, len(body) - 28)
        self.assertEqual((sine, cosine, vertical, ms, timestamp, facing), (0, 1, -8, 0, 500, 2.5))
        self.assertAlmostEqual(horizontal, 57.11635, places=4)
        self.assertEqual(self.status(), "started")
        self.assertEqual(self.play.tick_forced_movement(), 100.1)
        self.world.move_fall.assert_not_called()
        self.clock.return_value = 100.2
        self.play.tick_forced_movement()
        args, kwargs = self.world.move_fall.call_args
        self.assertGreater(args[0][2], 10)
        self.assertEqual(args[1:3], (2.5, 200))
        self.assertEqual(kwargs["forced_direction"], (0, 1))
        self.assertFalse(kwargs["landed"])
        self.clock.return_value = 102
        self.assertIsNone(self.play.tick_forced_movement())
        self.assertEqual(self.status(), "landed")
        args, kwargs = self.world.move_fall.call_args
        self.assertTrue(kwargs["landed"])
        self.assertAlmostEqual(args[0][2], 0)
        self.assertEqual(self.play.pos_corrected, 1)
        self.play.tick_forced_movement()
        self.assertEqual(self.world.move_fall.call_count, 2)

    def test_wrong_character_and_unknown_floor_do_not_start_a_launch(self):
        self.receive(WEST, FlatFloor())
        self.world.emit.assert_not_called()
        self.receive()
        self.assertEqual(self.status(), "landing_unknown")
        self.world.send_packet.assert_not_called()
        self.assertFalse(self.play.knockback.active)

    def test_thunderstorm_hits_sloping_terrain_before_a_lower_model(self):
        self.world.char_guid = 0x0700000000000001
        self.world.map_id = 1
        self.world.pos = (1181.755, -4300.455, 22.055)

        def ground(data, map_id, x, y):
            return 21.28 - 0.005 * (x - 1181.755)

        with patch.object(knockback.water, "ground_at", side_effect=ground), \
                patch.object(knockback.water, "column_at", return_value=None):
            self.receive(STORM, FlatFloor(), "data")
        self.assertEqual(self.status(), "started")
        motion = self.play.knockback
        self.assertEqual((motion.launch.horizontal, motion.launch.vertical), (30, -6))
        self.assertGreater(motion.duration, 0.7)
        self.assertLess(motion.duration, 0.8)
        x, y, z = motion.destination
        self.assertAlmostEqual(z, ground("data", 1, x, y))
        self.assertAlmostEqual(z, motion.launch.position(self.world.pos, motion.duration)[2], places=3)
        self.clock.return_value = 101
        self.play.tick_forced_movement()
        self.assertEqual(self.status(), "landed")
        self.assertEqual(self.world.move_fall.call_args.args[0], motion.destination)

    def test_model_floors_above_and_below_terrain(self):
        self.world.map_id = 559
        for height in (-0.1, 50):
            with self.subTest(height=height), patch.object(knockback.water, "ground_at", return_value=height), \
                    patch.object(knockback.water, "column_at", return_value=None):
                self.receive(EAST, FlatFloor(), "data")
                self.assertTrue(self.play.knockback.active)
                self.assertAlmostEqual(self.play.knockback.destination[2], 0)

    def test_water_or_missing_support_does_not_report_a_dry_landing(self):
        self.world.map_id = 1
        empty = Mock()
        empty.first_hit.return_value = None
        for ground, column in ((0, (0, 4)), (None, None)):
            with self.subTest(ground=ground), patch.object(knockback.water, "ground_at", return_value=ground), \
                    patch.object(knockback.water, "column_at", return_value=column):
                self.receive(EAST, empty, "data")
                self.assertEqual(self.status(), "landing_unknown")
                self.world.send_packet.assert_not_called()

    def test_no_impulse_during_swimming_or_taxi_flight(self):
        self.play.extra_move_flags = knockback.swimming.SWIMMING
        self.receive(EAST, FlatFloor())
        self.play.extra_move_flags = 0
        self.play.taxi_spline = object()
        self.receive(EAST, FlatFloor())
        self.world.send_packet.assert_not_called()

    def test_character_correction_cancels_old_landing(self):
        self.receive(EAST, FlatFloor())
        self.play.pos_corrected += 1
        self.clock.return_value = 102
        self.play.tick_forced_movement()
        self.assertEqual(self.status(), "interrupted")
        self.world.move_fall.assert_not_called()

    def test_vertical_wall_on_descent_does_not_count_as_a_landing(self):
        class Wall:
            def first_hit(self, map_id, a, b):
                if a[0] < 36 <= b[0]:
                    return SimpleNamespace(point=(36, 2, 11))
                return None

        self.receive(EAST, Wall())
        self.assertEqual(self.status(), "landing_unknown")
        self.world.send_packet.assert_not_called()

    def test_ceiling_on_ascent_does_not_count_as_a_landing(self):
        collision = Mock()
        collision.first_hit.return_value = SimpleNamespace(point=(2, 2, 11))
        self.receive(EAST, collision)
        self.assertEqual(self.status(), "landing_unknown")
        self.world.send_packet.assert_not_called()
