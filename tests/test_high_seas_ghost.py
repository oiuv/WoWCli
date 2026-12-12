import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import death_recovery, high_seas_ghost as ghosts


class HighSeasGhostTests(unittest.TestCase):
    def setUp(self):
        self.body = (2450.91, -4094.75, 15.39)
        self.play = SimpleNamespace(
            is_ghost=Mock(return_value=True), vehicle=False, rooted=False, pending_worldport=None,
            run_speed=lambda: 10.5, extra_move_flags=0, pos_corrected=0, posture=Mock(),
            walk_to=Mock(return_value="ok"), me=Mock(),
        )
        self.world = SimpleNamespace(
            play=self.play, map_id=1099, pos=ghosts._EDGE, char_guid=3, _mguid=lambda: 3,
            on_transport=False, move_fall=Mock(), move_stop=Mock(), move_forward=Mock(),
            pump=Mock(), emit=Mock(), reclaim_corpse=Mock(),
        )
        for method in (self.world.move_forward, self.world.move_fall):
            method.side_effect = lambda point, *_a, **_k: setattr(self.world, "pos", point)

    def test_water_route_needs_a_ghost_and_a_body_near_the_net(self):
        self.play.is_ghost.return_value = False
        self.assertEqual(ghosts.return_to_ship(self.world, self.body, 60), "water_route_unavailable")
        self.play.is_ghost.return_value = True
        self.assertEqual(ghosts.return_to_ship(self.world, ghosts._TURN, 60), "water_route_unavailable")
        self.play.walk_to.assert_not_called()

    def test_checks_the_whole_route_before_jumping(self):
        with patch.object(ghosts.nav, "default_data_dir", return_value="game"), \
                patch.object(ghosts.flight_route, "model_data", return_value=Mock()), \
                patch.object(ghosts.flight_route, "model_hit", return_value=None), \
                patch.object(ghosts.water, "column_at", return_value=None):
            self.assertEqual(ghosts.return_to_ship(self.world, self.body, 60), "water_route_unavailable")
            self.world.move_fall.assert_not_called()
            self.assertEqual(self.play.extra_move_flags, 0)

    def test_midair_correction_stops_movement_and_restores_the_flags(self):
        self.world.pump.side_effect = lambda _: setattr(self.play, "pos_corrected", 1)
        with patch.object(ghosts.nav, "default_data_dir", return_value="game"), \
                patch.object(ghosts.flight_route, "model_data", return_value=Mock()), \
                patch.object(ghosts.flight_route, "model_hit", return_value=None), \
                patch.object(ghosts.water, "column_at", return_value=(-32., 0.)):
            self.assertEqual(ghosts.return_to_ship(self.world, self.body, 60), "movement_interrupted")
        self.assertEqual(self.play.extra_move_flags, 0)
        self.world.move_fall.assert_called_once()
        self.world.move_forward.assert_not_called()

    def test_selected_route_goes_around_a_ship_and_leaves_reclaim_to_the_player(self):
        recovery = death_recovery.DeathRecovery()
        recovery.corpse = death_recovery.CorpseLocation(1099, 1099, self.body)

        def blocked(_collision, _map, start, end):
            return object() if start[0] < 2200 and end == ghosts._NET else None

        with patch.object(ghosts.nav, "default_data_dir", return_value="game"), \
                patch.object(ghosts.flight_route, "model_data", return_value=Mock()), \
                patch.object(ghosts.flight_route, "model_hit", side_effect=blocked), \
                patch.object(ghosts.water, "column_at", return_value=(-32., 0.)):
            self.assertEqual(recovery.return_or_reclaim(self.world, "corpse-return", 60, via="water"), "in_range")
        self.assertLess(math.dist(self.world.pos, self.body), death_recovery.RECLAIM_RADIUS)
        self.assertIn(ghosts._TURN, [c.args[0] for c in self.world.move_forward.call_args_list])
        self.assertEqual(self.play.extra_move_flags, 0)
        self.world.reclaim_corpse.assert_not_called()

    def test_only_corpse_return_accepts_the_water_option(self):
        for action, value in (("corpse-return", "air"), ("corpse-reclaim", "water")):
            with self.assertRaisesRegex(ValueError, "usage"):
                death_recovery.DeathRecovery().execute(self.world, action, [], {"via": value})
