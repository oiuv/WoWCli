import json
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import swim_shore, swimming


class SwimShoreTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w = self.world
        w.char_guid, w.map_id, w.pos, w.orientation = cli.player_guid(3), 1, (0., 0., -2.), 0.
        w.emit, w.send_packet, w.pump = Mock(), Mock(), Mock()
        w.play.objs[w.char_guid] = cli.TrackedObject(w.char_guid, 4)
        w._observe_walk_area_triggers = Mock(return_value=False)
        self.terrain = Mock()
        self.terrain.height.side_effect = lambda map_id, x, y, z: z + 0.5
        self.models = Mock()
        self.models.first_hit.return_value = None
        for p in (
            patch.object(cli, "nav_module", return_value=self.terrain),
            patch.object(swim_shore.flight_route, "model_data", return_value=self.models),
            patch.object(swim_shore.water, "column_at",
                         side_effect=lambda data, map_id, x, y: (min(-0.1, x * 0.5 - 2), 0.) if x < 4 else None),
            patch.object(swim_shore.water, "ground_at", side_effect=lambda data, map_id, x, y: (x - 4) * 0.3),
        ):
            p.start()
            self.addCleanup(p.stop)

    def ashore(self, args):
        cli.run_verb(self.world, None, "swim-ashore " + args, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("swim_ashore_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_preview_and_move_switch_gaits_at_the_bank(self):
        w = self.world
        preview = self.ashore("6,0 preview=1")
        self.assertEqual(preview["status"], "ready")
        self.assertEqual(preview["ascent"], [0., 0., -.25])
        self.assertEqual(preview["bank"], [4., 0., .15])
        self.assertFalse(preview["movement_sent"])
        self.assertEqual(w.pos, (0., 0., -2.))
        w.send_packet.assert_not_called()

        result = self.ashore("6,0")
        self.assertEqual(result["status"], "ashore")
        self.assertEqual(result["position"], preview["destination"])
        stops = [cli.mv_read_status(call.args[1], cli.MSE_STOP)
                 for call in w.send_packet.call_args_list if call.args[0] == cli.MSG_MOVE_STOP]
        self.assertEqual([p["mflags"] for p in stops], [swimming.SWIMMING, swimming.SWIMMING, 0])
        self.assertAlmostEqual(stops[1]["x"], 4.)
        self.assertAlmostEqual(stops[2]["x"], 6.)
        self.assertEqual(w.play.extra_move_flags, 0)

    def test_unusable_route_sends_no_movement(self):
        position = self.world.pos
        self.assertEqual(self.ashore("3,0")["status"], "destination_in_water")
        self.terrain.height.return_value = None
        self.terrain.height.side_effect = None
        self.assertEqual(self.ashore("6,0")["status"], "bank_unavailable")
        self.models.first_hit.return_value = True
        self.assertEqual(self.ashore("6,0")["status"], "model_blocks_path")
        self.assertEqual(self.world.pos, position)
        self.world.send_packet.assert_not_called()
