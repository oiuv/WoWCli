import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay.spell_focus import execute, locate


class SpellFocusTests(unittest.TestCase):
    def setUp(self):
        self.objects = {}
        self.cache = SimpleNamespace(prime_givers=Mock(), game_objects={})
        self.world = SimpleNamespace(map_id=0, pos=(0, 0, 0), quest_discovery=self.cache,
                                     client_catalog=Mock(), play=SimpleNamespace(objs=self.objects))
        self.world.client_catalog.spell_focus.return_value = {"id": 3, "name": "Forge"}

    def add(self, key, entry, pos, focus=3, radius=10):
        self.objects[key] = SimpleNamespace(guid=key, entry=entry, kind="go", go_type=8, position=lambda: pos)
        self.cache.game_objects[entry] = {"focus_id": focus, "focus_radius": radius}

    def test_filter_prime_unique_entries_and_prefer_a_usable_object(self):
        self.add(1, 100, (0, 1, 0), 1)
        self.add(2, 200, (0, 0, 5), radius=4)
        self.add(3, 300, (1, 0, 6))
        self.add(4, 300, (0, 16, 0))
        result = locate(self.world, 2657)
        self.cache.prime_givers.assert_called_once_with(self.world, [("go", 100), ("go", 200), ("go", 300)])
        self.assertEqual([row["guid"] for row in result["objects"]], ["3", "2", "4"])
        self.assertEqual((result["status"], result["suggested_guid"]), ("in_range", "3"))
        self.assertNotIn("approach", result)

    def test_exclusive_spherical_radius_and_no_automatic_travel(self):
        self.add(1, 111, (0, 6, 8))
        result = locate(self.world, 2657)
        self.assertEqual(result["status"], "too_far")
        self.assertEqual(result["approach"], "goto-path 0.000,6.000,8.000 map=0 range=4")
        self.assertEqual(self.world.pos, (0, 0, 0))
        self.add(1, 111, (0, 0, 9.9999))
        self.assertEqual(locate(self.world, 2657)["status"], "in_range")

    def test_incomplete_observations_and_despawn(self):
        self.add(1, 111, (0, 0, 0))
        self.cache.game_objects.clear()
        self.assertEqual(locate(self.world, 2657)["unresolved_entries"], [111])
        self.cache.prime_givers.side_effect = lambda *_: self.objects.clear()
        self.assertEqual(locate(self.world, 2657)["status"], "not_visible")
        self.cache.prime_givers.side_effect = lambda *_: setattr(self.world, "map_id", 1)
        self.assertEqual(locate(self.world, 2657)["status"], "unknown")

    def test_no_requirement_missing_data_and_invalid_arguments(self):
        self.world.client_catalog.spell_focus.return_value = None
        self.assertEqual(locate(self.world, 3275)["status"], "not_required")
        self.world.client_catalog.spell_focus.side_effect = FileNotFoundError("no data")
        self.assertEqual(locate(self.world, 3275)["status"], "data_unavailable")
        for args in ([], ["-1"], ["0"], ["foo"], ["1", "2"], ["4294967296"]):
            with self.assertRaises(ValueError):
                execute(self.world, args)
        self.cache.prime_givers.assert_not_called()
