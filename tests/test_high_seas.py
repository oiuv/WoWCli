import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import high_seas


class HighSeasPathTests(unittest.TestCase):
    start = (2450.91, -4094.75, 15.39)
    end = (2457.84, -4115.81, 20.84)
    blocked = None, "deck_unreachable"

    def test_connected_deck_uses_complete_path_even_when_partial_is_allowed(self):
        world = SimpleNamespace(map_id=1099)
        terrain = Mock()
        terrain.find_path.return_value = [self.start, (2455., -4102., 14.8), self.end]
        with patch.object(cli, "nav_module", return_value=terrain):
            points, result = cli.PlayState(world).nav_path(self.start, self.end, step=1., z_lift=0.25)
        terrain.find_path.assert_called_once_with(1099, self.start, self.end, step=1., allow_partial=False)
        self.assertEqual(result, "ok")
        self.assertAlmostEqual(points[1][2], 15.05)

    def test_missing_or_detached_decks_never_fall_back_to_a_straight_line(self):
        terrain = Mock()
        for result in (None, [], [self.start], [self.end]):
            terrain.find_path.return_value = result
            self.assertEqual(high_seas.path(terrain, self.start, self.end, None, .5), self.blocked)
        terrain.find_path.side_effect = RuntimeError("no mesh")
        self.assertEqual(high_seas.path(terrain, self.start, self.end, None, .5), self.blocked)
        self.assertEqual(high_seas.path(None, self.start, self.end, None, .5), self.blocked)
