import json
import math
import unittest
from unittest.mock import Mock, patch

from navpath import nav
from wowcli import cli
from wowcli.gameplay import jumping, mounts, posture


class JumpTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w = self.w
        w.char_guid, w.map_id, w.pos = cli.player_guid(1), 1, (0, 0, 0)
        w.orientation = math.pi / 2
        w.emit, w.send_packet, w.pump = Mock(), Mock(), Mock()
        self.me = cli.TrackedObject(w.char_guid, 4)
        w.play.objs[w.char_guid] = self.me
        self.collision = Mock()
        self.collision.first_hit.return_value = None
        self.terrain = Mock(NavError=nav.NavError)
        self.terrain.height.return_value = [0.23]
        self.terrain.default_data_dir.return_value = "data"
        self._patch(cli, "nav_module", self.terrain)
        self._patch(jumping.flight_route, "model_data", self.collision)
        self.ground = self._patch(jumping.water, "ground_at", 0.0)
        self.water = self._patch(jumping.water, "column_at", None)

    def _patch(self, obj, name, value):
        patcher = patch.object(obj, name, return_value=value)
        self.addCleanup(patcher.stop)
        return patcher.start()

    def run_jump(self, args=""):
        cli.run_verb(self.w, None, "jump " + args, strict=True)
        self.assertEqual(self.w.emit.call_args.args, ("jump_result",))
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def test_preview_leaves_posture_and_position_unchanged_then_runs_along_heading(self):
        self.me.fields[self.w.play.posture.field] = posture.SIT
        preview = self.run_jump("forward preview=1")
        self.assertEqual(preview["status"], "ready")
        self.assertFalse(preview["movement_sent"])
        self.assertAlmostEqual(preview["expected_landing"][0], 0)
        self.assertAlmostEqual(preview["expected_landing"][1], 5.77, delta=0.01)
        self.assertEqual(self.w.pos, (0, 0, 0))
        self.w.send_packet.assert_not_called()
        self.w.pump.assert_not_called()
        result = self.run_jump("forward")
        self.assertEqual(result["status"], "landed")
        self.assertEqual(result["position"], preview["expected_landing"])
        self.assertTrue(result["movement_sent"])
        self.assertAlmostEqual(sum(c.args[0] for c in self.w.pump.call_args_list), 0.825, places=3)
        ops = [c.args[0] for c in self.w.send_packet.call_args_list]
        self.assertEqual(ops[:2], [posture.CHANGE, cli.MSG_MOVE_JUMP])
        self.assertEqual(ops[-2:], [cli.flying_mount.FALL_LAND, cli.MSG_MOVE_STOP])

    def test_jump_in_place_has_a_peak_and_no_horizontal_motion(self):
        positions = []
        self.w.pump.side_effect = lambda dt: positions.append(self.w.pos)
        result = self.run_jump()
        self.assertEqual(result["status"], "landed")
        self.assertGreater(max(p[2] for p in positions), 1.6)
        self.assertEqual({p[:2] for p in positions}, {(0, 0)})
        self.assertEqual(result["position"], [0, 0, 0])

    def test_correction_or_new_map_interrupts_without_sending_an_old_landing(self):
        def transfer(dt):
            self.w.map_id, self.w.pos = 571, (70, 10, 50)

        def correction(dt):
            self.w.play.pos_corrected += 1
            self.w.pos = (80, -3, 1)

        for interrupt in (transfer, correction):
            self.w.map_id, self.w.pos = 1, (0, 0, 0)
            self.w.send_packet.reset_mock()
            self.w.pump.side_effect = interrupt
            result = self.run_jump("forward")
            self.assertEqual(result["status"], "interrupted")
            self.assertEqual(result["position"], list(self.w.pos))
            self.assertEqual(self.w.send_packet.call_count, 1)

    def test_water_drop_and_low_ceiling_prevent_launch(self):
        self.water.return_value = (-1, 1)
        self.assertEqual(self.run_jump()["status"], "ground_unknown")
        self.water.return_value = None
        self.ground.side_effect = lambda d, m, x, y: 0 if y < 3 else -4
        self.assertEqual(self.run_jump("forward")["status"], "unsafe_landing")
        self.ground.side_effect = None
        self.collision.first_hit.side_effect = lambda m, a, b: True if a[2] < 3 <= b[2] else None
        self.assertEqual(self.run_jump()["status"], "blocked")
        self.w.send_packet.assert_not_called()

    def test_reject_no_navigation_or_lost_control(self):
        self.terrain.height.side_effect = nav.NavError("missing helper")
        self.assertEqual(self.run_jump()["status"], "navigation_unavailable")
        self.w.play.rooted = True
        self.assertEqual(self.run_jump()["status"], "rooted")
        self.w.play.rooted = False
        self.me.fields[cli.UF_UNIT_FLAGS] = mounts.UNIT_FLAG_MOUNT
        self.assertEqual(self.run_jump()["status"], "mounted")
        self.me.fields[cli.UF_UNIT_FLAGS] = 0
        self.w.play.knockback.active = True
        self.assertEqual(self.run_jump()["status"], "movement_busy")
        self.w.send_packet.assert_not_called()

    def test_argument_errors_do_not_send_movement(self):
        for invalid in ("60", "forward forward", "preview=0", "preview=1 forward", "left"):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.run_jump(invalid)
        self.w.send_packet.assert_not_called()
