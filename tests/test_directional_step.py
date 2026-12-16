import json
import math
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import directional_step, mounts, movement_speed, posture, step_packets


class DirectionalStepTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w = self.w
        w.char_guid, w.map_id, w.pos = 0x0700000000000752, 1, (0., 0., 0.)
        w.orientation = math.pi / 2
        w.emit, w.send_packet, w.pump = Mock(), Mock(), Mock()
        self.me = cli.TrackedObject(w.char_guid, 4)
        w.play.objs[w.char_guid] = self.me
        w.play.nav_path = Mock(side_effect=lambda a, b, **kw: ([a, b], "ok"))
        w._observe_walk_area_triggers = Mock(return_value=False)
        self.collision = Mock()
        self.collision.first_hit.return_value = None
        self._patch(cli, "nav_module", Mock())
        self._patch(directional_step.foot_path, "monotonic", 0.)
        self._patch(directional_step.flight_route, "model_data", self.collision)
        self.water = self._patch(directional_step.water, "column_at", None)

    def _patch(self, obj, name, value):
        patcher = patch.object(obj, name, return_value=value)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def step(self, args):
        cli.run_verb(self.w, None, "step " + args, strict=True)
        self.assertEqual(self.w.emit.call_args.args, ("step_result",))
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def test_explicit_loss_of_control_refuses_steps_before_any_path_or_packet(self):
        w = self.w
        w.play.control.movement.update(w, w.char_guid, False)
        result = self.step("left 4")
        self.assertEqual(result["status"], "movement_locked")
        self.assertFalse(result["movement_sent"])
        w.send_packet.assert_not_called()
        w.play.nav_path.assert_not_called()

    def test_four_directions_use_native_movement_and_preserve_facing(self):
        starts = {**step_packets.STARTS, "forward": (cli.MSG_MOVE_START_FORWARD, cli.MSE_START_FORWARD, 1)}
        for direction, x, y in (("left", -4, 0), ("right", 4, 0), ("forward", 0, 4), ("back", 0, -4)):
            with self.subTest(direction=direction):
                self.w.pos = (0., 0., 0.)
                self.w.send_packet.reset_mock()
                self.w.pump.reset_mock()
                result = self.step(direction + " 4")
                self.assertEqual(result["status"], "moved")
                self.assertAlmostEqual(self.w.pos[0], x)
                self.assertAlmostEqual(self.w.pos[1], y)
                self.assertEqual(self.w.orientation, math.pi / 2)
                speed = 4.5 if direction == "back" else 7.
                self.assertAlmostEqual(sum(c.args[0] for c in self.w.pump.call_args_list), 4 / speed)

                first, *beats, stop = [c.args for c in self.w.send_packet.call_args_list]
                opcode, fields, flag = starts[direction]
                self.assertEqual(first[0], opcode)
                self.assertEqual(cli.mv_read_status(first[1], fields)["mflags"], flag)
                for op, body in beats:
                    self.assertEqual(op, cli.MSG_MOVE_HEARTBEAT)
                    info = cli.mv_read_status(body, cli.MSE_HEARTBEAT)
                    self.assertEqual(info["mflags"], flag)
                    self.assertAlmostEqual(info["o"], math.pi / 2)
                if x:
                    self.assertEqual(stop[0], step_packets.STOP_STRAFE)
                    fields = step_packets.STOP_STRAFE_FIELDS
                else:
                    self.assertEqual(stop[0], cli.MSG_MOVE_STOP)
                    fields = cli.MSE_STOP
                end = cli.mv_read_status(stop[1], fields)
                self.assertEqual(end["mflags"], 0)
                self.assertAlmostEqual(end["x"], x)
                self.assertAlmostEqual(end["y"], y)
                self.assertAlmostEqual(end["o"], math.pi / 2)

    def test_deferred_start_action_runs_once_after_movement_begins(self):
        origin = (0., 0., 0.)
        destination = (0., 4., 0.)
        positions = []
        result = directional_step.foot_path.follow(
            self.w, [0., 4.], [origin, destination], "forward", self.w.orientation, lambda: 7.,
            start_action=lambda: positions.append(self.w.pos), start_after_step=True,
        )
        self.assertEqual(result["status"], "moved")
        self.assertEqual(len(positions), 1)
        self.assertTrue(0 < positions[0][1] < 4)

    def test_preview_preserves_seated_posture_then_stands_once(self):
        self.me.fields[self.w.play.posture.field] = posture.SIT
        self.me.speeds["runback"] = 3.
        result = self.step("back 3.5 preview=1")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["duration_ms"], 1167)
        self.assertFalse(result["movement_sent"])
        self.w.send_packet.assert_not_called()
        self.w.pump.assert_not_called()
        self.assertEqual(self.w.pos, (0., 0., 0.))
        self.assertEqual(self.step("back 3.5")["position"], result["destination"])
        ops = [c.args[0] for c in self.w.send_packet.call_args_list]
        self.assertEqual(ops[:2], [posture.CHANGE, step_packets.START_BACK])
        self.assertEqual(ops.count(posture.CHANGE), 1)

    def test_no_partial_path_detour_water_or_shoulder_collision(self):
        play = self.w.play
        play.nav_path.side_effect = None
        play.nav_path.return_value = ([self.w.pos, (-3, 0, 0)], "partial")
        self.assertEqual(self.step("left 4")["status"], "no_path")
        play.nav_path.return_value = ([self.w.pos, (-2, .5, 0), (-4, 0, 0)], "ok")
        self.assertEqual(self.step("left 4")["status"], "no_straight_path")
        play.nav_path.return_value = ([self.w.pos, (-4, 0, 0)], "ok")
        self.water.return_value = (-1., 1.)
        self.assertEqual(self.step("left 4")["status"], "in_water")
        self.water.return_value = None
        self.collision.first_hit.side_effect = lambda m, a, b: a[1] > .3 and a[2] > 1
        self.assertEqual(self.step("left 4")["status"], "obstacle")
        self.w.send_packet.assert_not_called()

    def test_transfer_or_correction_does_not_send_stale_stop(self):
        def transfer(_):
            self.w.play.teleport_arrival = {"map_id": 1}
            self.w.pos = (120., 1., 210.)

        def correction(_):
            self.w.play.pos_corrected += 1
            self.w.pos = (100., 2., 212.)

        for event in (transfer, correction):
            self.w.pos = (0., 0., 0.)
            self.w.pump.side_effect = event
            self.w.send_packet.reset_mock()
            result = self.step("right 4")
            self.assertEqual(result["status"], "interrupted")
            self.assertEqual(result["position"], list(self.w.pos))
            self.assertEqual(self.w.send_packet.call_count, 1)

    def test_packet_overhead_and_speed_change_during_backpedal(self):
        now = 0.
        waits = []
        self.me.speeds["runback"] = 4.

        def clock(dt):
            nonlocal now
            waits.append(dt)
            now += dt + .012
            self.me.speeds["runback"] = 2.

        self.w.pump.side_effect = clock
        with patch.object(directional_step.foot_path, "monotonic", side_effect=lambda: now):
            result = self.step("back 2")
        self.assertEqual(result["status"], "moved")
        self.assertAlmostEqual(result["moved_yards"], 2.)
        self.assertGreaterEqual(now, 1.)
        self.assertLessEqual(now, 1.012)
        self.assertEqual(len(waits), 9)

    def test_backward_speed_update_and_acknowledgement(self):
        body = bytes.fromhex("e00500000053060600001040")
        self.w.play._on_packet(movement_speed.SET_RUN_BACK_SPEED, body)
        self.w.play.apply_speeds()
        op, data = self.w.send_packet.call_args.args
        self.assertEqual(op, 0x0158)
        self.assertEqual(struct.unpack_from("<fI", data), (2.25, 5))
        cli.run_verb(self.w, None, "state", strict=True)
        state = json.loads(self.w.emit.call_args.kwargs["data"])
        self.assertEqual(state["orientation"], math.pi / 2)
        self.assertEqual(state["walk_speed_yards_per_second"], 2.5)
        self.assertEqual(state["runback_speed_yards_per_second"], 2.25)
        self.assertEqual(self.step("back 4.5 preview=1")["duration_ms"], 2000)
        self.assertEqual(self.step("left 7 preview=1")["duration_ms"], 1000)
        with self.assertRaises(ValueError):
            movement_speed.decode_run_back_speed(cli.ByteReader(body + b"x"))

    def test_invalid_distance_direction_or_control(self):
        for args in ("", "left", "up 5", "right x", "forward nan", "back inf", "back -1",
                     "left 0", "right 20.01", "left 4 preview=0"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.step(args)
        self.me.fields[cli.UF_UNIT_FLAGS] = mounts.UNIT_FLAG_MOUNT
        self.assertEqual(self.step("left 5")["status"], "mounted")
        self.me.fields[cli.UF_UNIT_FLAGS] = 0
        self.w.play.rooted = True
        self.assertEqual(self.step("left 5")["status"], "rooted")
        self.w.play.nav_path.assert_not_called()
        self.w.send_packet.assert_not_called()
