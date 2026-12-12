import math
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import isle_decks


def ship_surface(display, origin, yaw, scale, a, b):
    # The only walkable connection between the two floors is the side stair.
    if a[:2] != b[:2]:
        return None
    x, y, z = a
    if -6.5 < y < -4.5:
        height = 5.03 + min(4.6, max(0, (x - 14) * 0.9))
    else:
        height = 5.03 if x < 19 else 9.63
    return z - height if b[2] <= height <= z else None


class IsleDeckTests(unittest.TestCase):
    def setUp(self):
        self.ship = SimpleNamespace(position=lambda: (0, 0, 0), o=0, entry=215423)
        self.play = SimpleNamespace(nearest=Mock(return_value=self.ship))
        self.collision = SimpleNamespace(object_surface_hit=ship_surface)
        self.lower = (0, 0, 5.4)
        self.upper = (30, 4, 10.1)

    def test_deck_path_climbs_and_descends_stairs_without_crossing_the_wall(self):
        with patch.object(isle_decks.flight_route, "model_data", return_value=self.collision):
            for start, goal in ((self.lower, self.upper), (self.upper, self.lower)):
                path, status = isle_decks.path(self.play, None, start, goal, 0.25)
                self.assertEqual(status, "ok")
                self.assertLess(math.dist(path[-1], goal), 0.5)
                self.assertTrue(any(15 < x < 18 and y < -5 for x, y, z in path))
                self.assertTrue(all(abs(a[2] - b[2]) <= 0.95 for a, b in zip(path, path[1:])))

    def test_missing_or_broken_surface_does_not_route_under_the_ship(self):
        for collision in (None, SimpleNamespace(object_surface_hit=lambda *args: None)):
            with patch.object(isle_decks.flight_route, "model_data", return_value=collision):
                self.assertEqual(isle_decks.path(self.play, None, self.lower, self.upper, 0.5),
                                 (None, "deck_unreachable"))

    def test_off_ship_walks_keep_the_normal_navigation_path(self):
        self.assertIsNone(isle_decks.path(self.play, None, self.lower, (100, 20, 5), 0.5))
        self.assertIsNone(isle_decks.path(self.play, None, (0, 0, 0), (4, 4, 0), 0.5))
        self.play.nearest.return_value = None
        self.assertIsNone(isle_decks.path(self.play, None, self.lower, self.upper, 0.5))
