import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import movement_effects, water_walk


class WaterWalkTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid, w.map_id, w.pos, w.orientation = cli.player_guid(3), 1, (0., 0., 0.), 0.
        w.emit, w.send_packet, w.pump = Mock(), Mock(), Mock()
        w.play.objs[w.char_guid] = cli.TrackedObject(w.char_guid, 4)
        w.play.movement_effects.observe_self({"mflags": movement_effects.WATER_WALKING})
        w._observe_walk_area_triggers = Mock(return_value=False)
        self.terrain = self.stub(cli, "nav_module", Mock())
        self.terrain.height.return_value = .25
        self.models = self.stub(water_walk.flight_route, "model_data", Mock())
        self.models.first_hit.return_value = None
        self.column = self.stub(water_walk.water, "column_at", None)
        self.column.side_effect = lambda d, m, x, y: (-5., 0.) if 0 < x < 5 else None
        self.stub(water_walk.water, "ground_at", .2)

    def stub(self, parent, name, result):
        p = patch.object(parent, name, return_value=result)
        self.addCleanup(p.stop)
        f = p.start()
        return f if result is None else result

    def walk(self, args):
        cli.run_verb(self.w, None, "water-walk " + args, strict=True)
        self.assertEqual(self.w.emit.call_args.args, ("water_walk_result",))
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def test_water_levels_replace_the_submerged_floor_and_allow_a_dry_bank(self):
        plan = self.walk("5,0 preview=1")
        self.assertEqual((plan["status"], plan["destination"]), ("ready", [5., 0., .25]))
        self.w.send_packet.assert_not_called()
        self.assertEqual(self.walk("5,0 timeout=10")["status"], "moved")
        self.assertEqual(self.w.pos, (5., 0., .25))
        for call in self.w.send_packet.call_args_list[1:-1]:
            status = cli.mv_read_status(call.args[1], cli.MSE_HEARTBEAT)
            self.assertEqual(status["mflags"], movement_effects.WATER_WALKING | 1)
            self.assertGreaterEqual(status["z"], 0.)

    def test_raised_mesh_on_a_shallow_bank_does_not_create_a_false_drop(self):
        self.terrain.height.return_value = 1.01
        plan = self.walk("5,0 preview=1")
        self.assertEqual(plan["status"], "ready")
        self.assertAlmostEqual(plan["destination"][2], .35)

    def test_unavailable_and_lost_effect_stop_motion(self):
        self.w.play.movement_effects.observe_self({})
        self.assertEqual(self.walk("4,0")["status"], "water_walking_required")
        self.assertFalse(self.walk("4,0 preview=1")["water_walking"])
        self.w.send_packet.assert_not_called()
        self.w.play.movement_effects.observe_self({"mflags": movement_effects.WATER_WALKING})

        def lose(_):
            if self.w.pos[0] > 1:
                self.w.play.movement_effects.observe_self({})

        self.w.pump.side_effect = lose
        result = self.walk("5,0")
        self.assertEqual(result["status"], "water_walking_lost")
        self.assertTrue(1 < result["moved_yards"] < 5)
        op, stop = self.w.send_packet.call_args.args
        self.assertEqual(op, cli.MSG_MOVE_STOP)
        self.assertEqual(cli.mv_read_status(stop, cli.MSE_STOP)["mflags"], 0)

    def test_refuse_submerged_obstructed_or_incomplete_routes(self):
        self.w.pos = (1., 0., -3.)
        self.assertEqual(self.walk("5,0")["status"], "submerged")
        self.w.pos = (0., 0., 0.)
        self.models.first_hit.return_value = (1., 0., 0.)
        self.assertEqual(self.walk("5,0")["status"], "model_blocks_path")
        self.models.first_hit.return_value = None
        self.column.side_effect = None
        self.assertEqual(self.walk("5,0")["status"], "no_water")
        self.terrain.height.return_value = 5
        self.assertEqual(self.walk("5,0")["status"], "bank_unavailable")
        self.terrain.height.side_effect = struct.error("bad map")
        self.assertEqual(self.walk("5,0")["status"], "surface_data_unavailable")
        for args in ("", "1,2,3", "inf,2", "1,2 preview=0", "1,2 timeout=0", "1,2 timeout=2 timeout=4"):
            with self.assertRaises(ValueError):
                self.walk(args)
        self.w.send_packet.assert_not_called()
