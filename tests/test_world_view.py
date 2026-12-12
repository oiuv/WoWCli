import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import TrackedObject, UF_ENTRY, UF_GO_BYTES_1, UF_GO_FLAGS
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

    def test_nearby_updates_game_object_state_and_distinguishes_interaction_flags(self):
        gate = TrackedObject(12, 5)
        gate.pos = (4, 0, 0)
        gate.fields.update({UF_ENTRY: 181575, UF_GO_BYTES_1: 0x64FF0A01, UF_GO_FLAGS: 0x640014})
        world = SimpleNamespace(play=SimpleNamespace(objs={12: gate}), char_guid=99, pos=(0, 0, 0),
                                map_id=533, group_members={}, quest_discovery=SimpleNamespace(game_object=Mock(return_value=None)))

        def read():
            return nearby(world, UnitFields(1, 2, 3), radius=10, kind="go", entry=181575)["objects"][0]

        row = read()
        self.assertEqual((row["go_type"], row["go_state"], row["go_flags"]), (10, 1, 0x640014))
        self.assertEqual(row["interaction_blocks"], ["condition", "not_selectable"])
        gate.fields.update({UF_GO_BYTES_1: 0x64FF0A00, UF_GO_FLAGS: 3})
        self.assertEqual(read()["go_state"], 0)
        self.assertEqual(read()["interaction_blocks"], ["in_use", "locked"])
        gate.fields[UF_GO_FLAGS] = 0x28  # Transport and no-despawn are independent.
        self.assertEqual(read()["interaction_blocks"], [])
        del gate.fields[UF_GO_FLAGS]
        self.assertEqual(read()["go_flags"], 0)

    def test_dynamic_area_reports_spell_caster_duration_and_position(self):
        area = TrackedObject(12, 8)
        area.pos = (4, 0, 0)
        area.fields.update({5: 926, 8: 23, 9: 1, 10: 0xFFFFFFFF, 11: 141014})
        world = SimpleNamespace(play=SimpleNamespace(objs={12: area}), char_guid=99, pos=(0, 0, 0),
                                map_id=1098, group_members={})
        fields = UnitFields(1, 2, 3)
        self.assertEqual(nearby(world, fields, radius=10)["objects"], [])
        self.assertEqual(nearby(world, fields, radius=10, kind="area-trigger")["objects"], [{
            "guid": "12", "entry": 926, "kind": "area-trigger", "distance": 4,
            "position": (4, 0, 0), "spell_id": 141014, "caster_guid": str(2**32 + 23),
            "duration_ms": -1,
        }])
