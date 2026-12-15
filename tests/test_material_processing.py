import json
from time import monotonic
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import loot, material_processing


GUID = 0x400000000000000A
ORE = 2770
SKILLS = 100


def sample_window(loot_type=7):
    return {"source_guid": GUID, "loot_guid": GUID, "loot_type": loot_type,
            "items": [{"slot": 0, "entry": 774, "count": 1, "available": True}],
            "money_copper": 0, "currencies": []}


class MaterialProcessingTests(unittest.TestCase):
    def setUp(self):
        self.items = [(255, 23, GUID, ORE, 10), (255, 24, GUID + 1, ORE, 3)]
        player = SimpleNamespace(me=lambda: Mock(u32=lambda field: {SKILLS: 755, SKILLS + 128: 75}.get(field, 0)),
                                 is_dead=lambda: False, inventory=lambda: self.items, known_spells={31252},
                                 _wait=lambda condition, timeout: condition())
        templates = SimpleNamespace(fetch=Mock(), appearances={},
                                    records={ORE: SimpleNamespace(name="Copper Ore", flags=0x40000,
                                                                  required_skill_rank=20)})
        self.world = SimpleNamespace(play=player, loot_state=loot.LootSession(), item_templates=templates,
                                     casts=Mock(), emit=Mock(), client_catalog=Mock(lookup=lambda *_: None))

    def execute(self, args):
        position = [arg for arg in args if "=" not in arg]
        options = dict(arg.split("=", 1) for arg in args if "=" in arg)
        material_processing.execute(self.world, Mock(), SKILLS, "prospect", args, position, options)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_preview_and_short_stack_never_cast_or_merge_stacks(self):
        ready = self.execute(["255", "23"])
        short = self.execute([str(GUID + 1), "confirm=1"])
        self.assertEqual((ready["status"], ready["preview"], ready["required_count"], ready["skill_rank"]),
                         ("ready", True, 5, 75))
        self.assertEqual((short["status"], short["consumed_count"]), ("insufficient_stack", 0))
        self.world.casts.run.assert_not_called()

    def test_preserves_other_loot_and_matches_processing_type_before_resuming(self):
        window = sample_window(loot_type=8)
        self.world.loot_state.windows[GUID] = window
        result = self.execute([str(GUID), "confirm=1"])
        self.assertEqual(result["status"], "loot_pending")
        self.assertIs(self.world.loot_state.windows[GUID], window)
        self.world.casts.run.assert_not_called()

    def test_resumes_matching_window_and_checks_input_consumption(self):
        window = sample_window()
        self.world.loot_state.windows[GUID] = window

        def collect(*_):
            self.items[0] = (255, 23, GUID, ORE, 5)
            return {"loot_status": "closed", "products": [{"entry": 774, "count": 1, "status": "taken"}]}

        with patch.object(loot, "collect_processing_window", side_effect=collect) as collect_window:
            result = self.execute([str(GUID), "confirm=1"])
        self.assertIs(collect_window.call_args.args[2], window)
        self.assertEqual((result["status"], result["resumed"], result["consumed_count"]), ("processed", True, 5))
        self.world.casts.run.assert_not_called()

    def test_collection_reports_automatic_release_and_retains_failed_window(self):
        window = sample_window()
        self.world.loot_state.windows[GUID] = window
        error = {"inventory_reason": "inventory_full"}
        with patch.object(loot, "_take", return_value=([{"entry": 774, "count": 1, "status": "rejected"}], error)):
            result = loot.collect_processing_window(self.world, None, window, monotonic() + 3)
        self.assertEqual((result["loot_status"], result["inventory_errors"]), ("open", [error]))
        self.assertIs(self.world.loot_state.windows[GUID], window)

        def take(*_, **__):
            window["items"].clear()
            self.world.loot_state.windows.clear()
            return [{"entry": 774, "count": 1, "status": "taken"}], None

        with patch.object(loot, "_take", side_effect=take), patch.object(loot, "_close") as close:
            result = loot.collect_processing_window(self.world, None, window, monotonic() + 3)
        self.assertEqual((result["loot_status"], result["products"][0]["status"]), ("closed", "taken"))
        close.assert_not_called()
