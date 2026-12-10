import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay.world_view import UnitFields, nearby


class WorldViewTests(unittest.TestCase):
    def test_filter_does_not_query_hidden_or_out_of_range_objects(self):
        def unit(guid, x):
            return SimpleNamespace(guid=guid, entry=300, kind="unit", position=lambda: (x, 0, 0),
                                   vehicle_id=509 if guid == 12 else None,
                                   fields={1: 5}, health=20, max_health=20, alive=lambda: True)

        creature = Mock(return_value={"name": "Sample"})
        world = SimpleNamespace(play=SimpleNamespace(objs={i: unit(i, x)
            for i, x in ((10, 30), (12, 4), (13, 8), (99, 0))}),
            char_guid=99, pos=(0, 0, 0), map_id=0, group_members={},
            quest_discovery=SimpleNamespace(creature=creature))
        result = nearby(world, UnitFields(1, 2, 3), radius=10, kind="unit", entry=300, limit=1)
        self.assertEqual(result["matched"], 2)
        self.assertEqual(result["objects"][0]["guid"], "12")
        self.assertEqual(result["objects"][0]["name"], "Sample")
        self.assertEqual(result["objects"][0]["vehicle_id"], 509)
        creature.assert_called_once_with(world, 300)
