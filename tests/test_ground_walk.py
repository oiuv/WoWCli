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

    def teleport(self):
        w = self.world
        w.pos = (3688, 3577, 473)
        w.play.pos_corrected += 1
        w.play.teleport_arrival = {"position": w.pos, "kind": "same_map", "map_id": w.map_id}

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

    def test_bad_goals_cannot_start_movement(self):
        for arg in ("0,0", "0,0,nan", "1,2,3,4", "1,2,3 range=-1", "1,2,3 timeout=inf", "1,2,3 stuck=0"):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                self.walk(arg)
        self.world.move_forward.assert_not_called()
