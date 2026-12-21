import json
import unittest
from unittest.mock import Mock, patch

from wowcli import cli


class GroundWalkTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world = world
        world.char_guid = 7
        world.map_id = 571
        world.pos = (0, 0, 0)
        world.play.ok = Mock()
        world.play.nav_path = Mock(side_effect=lambda start, end: ([start, end], "ok"))
        world.play.run_speed = lambda: 7
        world.play.is_dead = lambda: False
        world.emit = Mock()
        world.pump = Mock()
        world.cancel_auto_repeat = Mock()
        world.move_stop = Mock()
        world.move_forward = Mock(side_effect=lambda pos, *a, **kw: setattr(world, "pos", pos))
        world._observe_walk_area_triggers = Mock(return_value=False)

    def walk(self, target):
        cli.run_verb(self.world, None, "goto-path " + target, strict=True)
        data, = [call.kwargs["data"] for call in self.world.emit.call_args_list if call.args[0] == "goto_result"]
        return json.loads(data)

    def test_native_timeout_returns_a_result_without_movement_or_direct_fallback(self):
        self.world.play.nav_path.return_value = (None, "navigation_timeout")
        self.world.play.nav_path.side_effect = None

        for preview in ("", " preview=1"):
            with self.subTest(preview=preview):
                self.world.emit.reset_mock()
                result = self.walk("12,0,0 timeout=1" + preview)
                self.assertEqual((result["status"], result["reason"]),
                                 ("navigation_timeout", "navigation_timeout"))
        self.world.move_forward.assert_not_called()

    def test_ground_route_during_taxi_does_not_report_arrival_or_start_moving(self):
        self.world.play.on_taxi = Mock(return_value=True)
        row = self.walk("0,0,0")
        self.assertEqual(row["status"], "on_taxi")
        self.world.play.nav_path.assert_not_called()
        self.world.move_forward.assert_not_called()

    def test_map_mismatch_stops_before_automatic_corpse_recovery(self):
        self.world.play.is_dead = lambda: True
        self.world.play.corpse_run = Mock()
        with self.assertRaises(cli.session.GameplayStopped) as caught:
            self.walk("12,0,0 map=249")
        self.assertEqual(caught.exception.details["reason"], "wrong-map have=571 want=249")
        self.world.play.corpse_run.assert_not_called()
        self.world.play.nav_path.assert_not_called()
        self.world.move_forward.assert_not_called()

    def teleport(self):
        w = self.world
        w.pos = (3688, 3577, 473)
        w.play.pos_corrected += 1
        w.play.teleport_arrival = {"position": w.pos, "kind": "same_map", "map_id": w.map_id}

    def test_control_loss_during_a_step_replans_from_the_server_position(self):
        w = self.world
        control = w.play.control.movement
        now = [0.0]

        def tick(dt):
            now[0] += dt
            if w.pump.call_count == 2:
                control.update(w, w.char_guid, False)
                w.pos = (1, 4, 0)
            elif 3 <= w.pump.call_count <= 7:
                self.assertEqual(w.move_forward.call_count, 2)
                w.move_stop.assert_not_called()
                w._observe_walk_area_triggers.assert_not_called()
                if w.pump.call_count == 6:
                    control.update(w, w.char_guid, True)
                if w.pump.call_count == 7:
                    control.update(w, w.char_guid)

        w.pump.side_effect = tick
        with patch.object(cli.time, "time", side_effect=lambda: now[0]):
            result = self.walk("9,0,0 range=0 stuck=1 timeout=9")
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(w.play.nav_path.call_count, 2)
        self.assertEqual(w.play.nav_path.call_args.args[0], (1, 4, 0))
        self.assertTrue(w.move_forward.call_args_list[2].kwargs["start"])
        w.move_stop.assert_called_once()

    def test_loss_of_control_timeout_never_sends_a_stop_or_changes_position(self):
        w = self.world
        w.play.control.movement.update(w, w.char_guid, False)
        now = [0.0]
        def tick(dt):
            now[0] += dt

        w.pump.side_effect = tick
        with patch.object(cli.time, "time", side_effect=lambda: now[0]):
            with self.assertRaises(cli.session.GameplayStopped) as caught:
                self.walk("9,0,0 stuck=.1 timeout=1")
        self.assertEqual(caught.exception.details["reason"], "movement-control-timeout dist=9.0")
        self.assertAlmostEqual(now[0], 1.0)
        w.play.nav_path.assert_not_called()
        w.move_forward.assert_not_called()
        w.move_stop.assert_not_called()
        self.assertEqual(w.pos, (0, 0, 0))

    def test_teleport_stops_before_observing_new_floor_or_sending_old_movement(self):
        w = self.world
        w.pump.side_effect = lambda dt: self.teleport() if w.pump.call_count == 2 else None
        data = self.walk("40,0,0 swim=1")
        self.assertEqual(data["status"], "teleported")
        self.assertEqual(data["position"], [3688, 3577, 473])
        self.assertEqual(data["arrival"]["kind"], "same_map")
        self.assertEqual(w.move_forward.call_count, 2)
        self.assertEqual(w.play.extra_move_flags, 0)
        w._observe_walk_area_triggers.assert_not_called()
        w.move_stop.assert_not_called()
        w.play.ok.assert_not_called()

    def test_last_step_area_trigger_can_replace_arrival(self):
        w = self.world
        w._observe_walk_area_triggers.return_value = True
        w.pump.side_effect = lambda dt: self.teleport() if w._observe_walk_area_triggers.called else None
        self.assertEqual(self.walk("2,0,0")["status"], "teleported")
        w.play.ok.assert_not_called()

    def test_previous_teleport_and_nonteleport_correction_allow_arrival(self):
        w = self.world
        w.play.teleport_arrival = {"kind": "same_map"}
        w.pump.side_effect = lambda dt: setattr(w.play, "pos_corrected", 1)
        data = self.walk("6,0,0 range=0")
        self.assertEqual(data["status"], "arrived")
        self.assertEqual(data["position"], [6, 0, 0])
        self.assertNotIn("arrival", data)
        w.play.ok.assert_called_once()
        w.move_stop.assert_called_once()

    def test_worldport_does_not_reuse_old_arrival(self):
        w = self.world
        w.play.teleport_arrival = {"kind": "same_map"}
        w.pump.side_effect = lambda dt: setattr(w.play, "pending_worldport", 0)
        data = self.walk("8,0,0")
        self.assertEqual(data["status"], "transfer_pending")
        self.assertEqual(data["target_map_id"], 0)
        self.assertNotIn("arrival", data)
        w.play.ok.assert_not_called()

    def test_preview_has_no_player_actions_even_when_dead(self):
        w = self.world
        w.play.is_dead = lambda: True
        w.play.corpse_run = Mock()
        w.play._ensure_hunter_pet = Mock()
        w.play.char_class = 3
        data = self.walk("3,4,0 map=571 preview=1")
        self.assertEqual(data["status"], "route_available")
        self.assertEqual(data["path_length"], 5)
        self.assertEqual(data["path_end"], [3, 4, 0])
        self.assertEqual(data["gap"], 0)
        self.assertTrue(data["preview"])
        self.assertFalse(data["partial"])
        for action in (w.play.corpse_run, w.play._ensure_hunter_pet, w.cancel_auto_repeat, w.move_forward, w.move_stop):
            action.assert_not_called()

    def test_partial_mesh_cannot_turn_into_a_straight_line(self):
        w = self.world
        w.play.nav_path = Mock(return_value=([(0, 0, 0), (20, 0, 0)], "partial"))
        for suffix in (" preview=1", ""):
            w.emit.reset_mock()
            data = self.walk("35,0,0 range=2" + suffix)
            self.assertEqual((data["status"], data["reason"]), ("no_path", "partial_path"))
            self.assertEqual(data["path_end"], [20, 0, 0])
            self.assertEqual(data["gap"], 15)
            self.assertEqual(data["position"], [0, 0, 0])
            self.assertTrue(data["partial"])
        w.move_forward.assert_not_called()
        w.play.ok.assert_not_called()

    def test_partial_endpoint_within_range_can_be_walked(self):
        self.world.play.nav_path = Mock(return_value=([(0, 0, 0), (5, 0, 0)], "partial"))
        data = self.walk("6,0,0 range=1")
        self.assertEqual(data["status"], "arrived")
        self.assertEqual(data["position"], [5, 0, 0])

    def test_no_mesh_and_displaced_endpoints_are_reported_before_moving(self):
        w = self.world
        cases = [(None, "nonav", "navigation_unavailable"), (None, "error", "navigation_error"),
                 (None, "nopath", "no_mesh_path"), (None, "deck_unreachable", "deck_unreachable"),
                 ([(0, 0, -20), (6, 0, 0)], "ok", "start_off_mesh"),
                 ([(0, 0, 0), (6, 0, 20)], "ok", "end_out_of_range")]
        for path, status, reason in cases:
            with self.subTest(status=status, reason=reason):
                w.emit.reset_mock()
                w.play.nav_path = Mock(return_value=(path, status))
                data = self.walk("6,0,0")
                self.assertEqual((data["status"], data["reason"]), ("no_path", reason))
        w.move_forward.assert_not_called()

    def test_position_correction_rechecks_the_remaining_route(self):
        w = self.world
        w.play.nav_path = Mock(side_effect=[([(0, 0, 0), (20, 0, 0)], "ok"),
                                           ([(3, 0, 0), (4, 0, 0)], "partial")])
        w.pump.side_effect = lambda dt: setattr(w.play, "pos_corrected", 1) if w.pump.call_count == 2 else None
        data = self.walk("20,0,0")
        self.assertEqual((data["status"], data["path_end"]), ("no_path", [4, 0, 0]))
        self.assertEqual(w.move_forward.call_count, 2)

    def test_preview_rejects_invalid_modes_and_reuses_arrival_tolerance(self):
        for option in ("preview=maybe", "preview=1 fly=1", "preview=1 swim=1"):
            with self.assertRaises(ValueError):
                self.walk("8,0,0 " + option)
        self.assertEqual(self.walk("0,0,3 preview=1")["status"], "in_range")
        self.world.play.nav_path.assert_not_called()
        self.world.move_forward.assert_not_called()

    def test_walking_preview_and_real_path_use_reported_speed_and_reset(self):
        w = self.world
        me = cli.TrackedObject(w.char_guid, 4)
        me.speeds["walk"] = 2.0
        w.play.objs[w.char_guid] = me
        preview = self.walk("7,0,0 walk=1 preview=1")
        self.assertEqual((preview["mode"], preview["yards_per_second"]), ("walk", 2))
        w.move_forward.assert_not_called()
        w.emit.reset_mock()
        result = self.walk("7,0,0 walk=1 range=0.5")
        self.assertEqual((result["status"], result["mode"]), ("arrived", "walk"))
        self.assertEqual(w.move_forward.call_args_list[1].args[0], (1, 0, 0))
        self.assertEqual(w.play.extra_move_flags, 0)
        self.assertEqual(w.play.ground_speed(), 7)
        w.emit.reset_mock()
        w.move_forward.reset_mock()
        self.walk("0,0,0 range=0.5")
        self.assertAlmostEqual(w.move_forward.call_args_list[1].args[0][0], 3.5)

    def test_real_walk_and_run_packets_bracket_movement(self):
        w = self.world
        del w.move_forward, w.move_stop
        w.send_packet = Mock()
        movement = cli.movement_speed
        self.walk("5,0,0 range=0.5 walk=1")
        packets = [c.args for c in w.send_packet.call_args_list]
        self.assertEqual([op for op, _ in packets], [0x08D1, cli.MSG_MOVE_START_FORWARD,
                         *([cli.MSG_MOVE_HEARTBEAT] * 4), cli.MSG_MOVE_STOP, 0x0979])
        sequences = {0x08D1: movement.WALK_MODE_FIELDS, 0x0979: movement.RUN_MODE_FIELDS,
                     cli.MSG_MOVE_START_FORWARD: cli.MSE_START_FORWARD, cli.MSG_MOVE_HEARTBEAT: cli.MSE_HEARTBEAT,
                     cli.MSG_MOVE_STOP: cli.MSE_STOP}
        decoded = [cli.mv_read_status(body, sequences[op]) for op, body in packets]
        self.assertEqual([item["mflags"] for item in decoded], [0x100] + [0x101] * 5 + [0x100, 0])
        self.assertEqual([item["x"] for item in decoded], [0, 0, 1.25, 2.5, 3.75, 5, 5, 5])
        self.assertTrue(all(item["guid"] == w.char_guid for item in decoded))

    def test_invalid_walk_modes_do_not_start_actions(self):
        for args in ("walk=-1", "walk=slow", "walk=1 swim=1", "walk=1 fly=1"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.walk("10,0,0 " + args)
        self.world.on_transport = True
        with self.assertRaises(ValueError):
            self.walk("10,0,0 walk=1")
        self.world.move_forward.assert_not_called()
        self.world.cancel_auto_repeat.assert_not_called()

    def test_teleport_clears_walking_without_stopping_on_the_old_floor(self):
        w = self.world
        w.pump.side_effect = lambda dt: self.teleport()
        result = self.walk("12,0,0 walk=1")
        self.assertEqual(result["status"], "teleported")
        self.assertEqual(w.play.extra_move_flags, 0)
        w.move_stop.assert_not_called()

    def test_bad_goals_cannot_start_movement(self):
        for arg in ("0,0", "0,0,nan", "1,2,3,4", "1,2,3 range=-1", "1,2,3 timeout=inf", "1,2,3 stuck=0"):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                self.walk(arg)
        self.world.move_forward.assert_not_called()
