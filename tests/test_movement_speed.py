import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import ByteReader, PlayState, TrackedObject
from wowcli.gameplay import movement_speed


PLAYER = 0x0700000000000752
MOUNTED = bytes.fromhex("c10603000000065333333341")
ON_FOOT = bytes.fromhex("c1060700000006530000e040")


class RunSpeedTests(unittest.TestCase):
    def test_decode_real_mount_and_dismount_speed_updates(self):
        guid, counter, speed = movement_speed.decode_run_speed(ByteReader(MOUNTED))
        self.assertEqual((guid, counter), (PLAYER, 3))
        self.assertAlmostEqual(speed, 11.2, places=5)
        self.assertEqual(movement_speed.decode_run_speed(ByteReader(ON_FOOT)), (PLAYER, 7, 7.0))

    def test_own_update_waits_for_position_and_echoes_counter_and_speed(self):
        world = SimpleNamespace(char_guid=PLAYER, pos=None, orientation=1.25,
                                _move_ts=lambda: 500, _transport_tuple=lambda: None,
                                send_packet=Mock(), emit=Mock())
        play = PlayState(world)
        player = TrackedObject(PLAYER, 4)
        play.objs[PLAYER] = player
        play._on_packet(movement_speed.SET_RUN_SPEED, MOUNTED)
        play.apply_speeds()
        world.send_packet.assert_not_called()

        world.pos = (1.0, 2.0, 3.0)
        play.apply_speeds()
        opcode, packet = world.send_packet.call_args.args
        self.assertEqual(opcode, movement_speed.ACK_RUN_SPEED)
        count, y, z, x, speed = struct.unpack_from("<I4f", packet)
        self.assertEqual((count, x, y, z), (3, 1.0, 2.0, 3.0))
        self.assertAlmostEqual(speed, 11.2, places=5)
        self.assertAlmostEqual(play.run_speed(), 11.2, places=5)
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]),
                         {"yards_per_second": 11.2, "counter": 3})
        self.assertFalse(play.pending_speeds)

        play._on_packet(movement_speed.SET_RUN_SPEED, ON_FOOT)
        play.apply_speeds()
        self.assertEqual(play.run_speed(), 7.0)
        self.assertEqual(world.send_packet.call_count, 2)

    def test_other_movers_do_not_change_the_players_run_speed(self):
        play = PlayState(SimpleNamespace(char_guid=PLAYER + 1))
        play._on_packet(movement_speed.SET_RUN_SPEED, MOUNTED)
        self.assertFalse(play.pending_speeds)
        self.assertEqual(play.run_speed(), 7.0)

    def test_swim_speed_uses_its_own_ack_and_does_not_change_run_speed(self):
        update = b"\x49" + struct.pack("<I", 9) + b"\x06" + struct.pack("<f", 7.5) + b"\x06\x53"
        self.assertEqual(movement_speed.decode_swim_speed(ByteReader(update)), (PLAYER, 9, 7.5))

        world = SimpleNamespace(char_guid=PLAYER, pos=(1.0, 2.0, 3.0), orientation=1.25,
                                _move_ts=lambda: 500, _transport_tuple=lambda: None,
                                send_packet=Mock(), emit=Mock())
        play = PlayState(world)
        play.objs[PLAYER] = TrackedObject(PLAYER, 4)
        play._on_packet(movement_speed.SET_SWIM_SPEED, update)
        play.apply_speeds()

        opcode, packet = world.send_packet.call_args.args
        self.assertEqual(opcode, movement_speed.ACK_SWIM_SPEED)
        self.assertEqual(struct.unpack_from("<ffIff", packet), (7.5, 2.0, 9, 3.0, 1.0))
        self.assertEqual((play.run_speed(), play.swim_speed()), (7.0, 7.5))
        self.assertFalse(play.pending_speeds)

    def test_walk_acknowledges_in_arrival_order_and_updates_only_walk_mode(self):
        world = SimpleNamespace(char_guid=PLAYER, pos=None, orientation=1.25,
                                _move_ts=lambda: 500, _transport_tuple=lambda: None,
                                send_packet=Mock(), emit=Mock())
        play = PlayState(world)
        play.objs[PLAYER] = TrackedObject(PLAYER, 4)
        update = bytes.fromhex("54 06 00 00 00 00 00 a0 3f 53 06 06")
        play._on_packet(movement_speed.SET_WALK_SPEED, update[:-1] + b"\x07")
        self.assertFalse(play.pending_speeds)
        play._on_packet(movement_speed.SET_WALK_SPEED, update)
        play._on_packet(movement_speed.SET_RUN_SPEED, ON_FOOT)
        play.apply_speeds()
        world.send_packet.assert_not_called()
        world.pos = (1., 2., 3.)
        play.apply_speeds()
        first, second = world.send_packet.call_args_list
        self.assertEqual((first.args[0], second.args[0]), (0x00DB, 0x10F3))
        self.assertEqual(struct.unpack_from("<I4f", first.args[1]), (6, 1.25, 1., 2., 3.))
        self.assertEqual(world.emit.call_args_list[0].args[0], "walk_speed_changed")
        self.assertEqual((play.ground_speed(), play.walk_speed()), (7., 1.25))
        play.extra_move_flags = movement_speed.WALKING
        self.assertEqual(play.ground_speed(), 1.25)
        self.assertFalse(play.pending_speeds)
        for bad in (update + b"x", update[:5] + struct.pack("<f", float("nan")) + update[9:]):
            with self.assertRaises(ValueError):
                movement_speed.decode_walk_speed(ByteReader(bad))
