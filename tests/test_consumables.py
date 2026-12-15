import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import consumables, item_templates


GUID, STONE = 0x4000000000000003, 0x4000000000000004


class ConsumableTests(unittest.TestCase):
    def setUp(self):
        self.rows = [(255, 23, GUID, 76097, 2), (255, 24, STONE, 5512, 1)]
        self.me = SimpleNamespace(health=100, max_health=500, fields={20: 50}, u32=lambda _: 0)
        stone = SimpleNamespace(u32=lambda i: 3 if i == 11 else 0)
        self.timer = Mock(return_value={"observed": [], "estimated_items": []})
        combat = SimpleNamespace(auras={42: {}}, cooldown_snapshot=self.timer)
        player = SimpleNamespace(inventory=lambda: self.rows, me=lambda: self.me, player_level=lambda: 90,
                                 char_class=8, combat=combat, objs={STONE: stone}, is_dead=lambda: False)
        templates = item_templates.ItemTemplates()
        templates.fetch = Mock()
        templates.records[76097] = item_templates.ItemTemplate("Master Healing Potion", (0, 0, 0), 0, 0,
                                                               class_mask=-1, race_mask=-1, use_spells=(105708,))
        templates.records[5512] = item_templates.ItemTemplate("Healthstone", (0, 0, 0), 0, 0,
                                                              class_mask=-1, race_mask=-1, use_spells=(6262,))
        templates.appearances[76097] = item_templates.ItemAppearance(0, 1, 0)
        self.log = SimpleNamespace(sequence=4, events=[])
        self.world = SimpleNamespace(play=player, char_guid=42, char_race=1, emit=Mock(), item_templates=templates,
                                     client_catalog=Mock(), combat_log=self.log)

    def call(self, verb, *args):
        positional = [arg for arg in args if "=" not in arg]
        options = dict(arg.split("=", 1) for arg in args if "=" in arg)
        consumables.execute(self.world, Mock(), (100, 10, 20), verb, args, positional, options)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    @patch.object(consumables.item_use, "confirm")
    def test_list_filter_and_preview_do_not_consume(self, confirm):
        stone, = self.call("consumables", "healthstone")["items"]
        self.assertEqual((stone["item_id"], stone["charges"], stone["status"]), (5512, 3, "ready"))
        potion = self.call("consume", str(GUID))
        self.assertEqual((potion["kind"], potion["preview"], potion["stack_count"]), ("potion", True, 2))
        confirm.assert_not_called()

    @patch.object(consumables.item_use, "confirm")
    def test_observed_shared_cooldown_blocks_use(self, confirm):
        self.world.client_catalog.item_use_cooldown.return_value = (4, 0, 60000)
        self.timer.return_value = {"observed": [{"spell_id": 900, "item_id": 8, "category": 4,
                                                 "on_hold": False, "remaining_ms": 600,
                                                 "category_remaining_ms": 500}], "estimated_items": []}
        result = self.call("consume", "255", "23", "confirm=1")
        self.assertEqual(result["status"], "cooldown")
        self.assertEqual(result["cooldown"]["item_id"], 8)
        self.assertFalse(result["cooldown"]["estimated"])
        self.timer.return_value["estimated_items"] = self.timer.return_value.pop("observed")
        self.timer.return_value["observed"] = []
        estimate = self.call("consume", str(GUID), "confirm=1")
        self.assertEqual(estimate["status"], "cooldown")
        self.assertTrue(estimate["cooldown"]["estimated"])
        confirm.assert_not_called()

    @patch.object(consumables.item_use, "confirm")
    def test_use_reports_only_matching_new_self_effects(self, confirm):
        def used(*args, **kwargs):
            self.rows[0] = (255, 23, GUID, 76097, 1)
            self.me.health = 200
            common = {"type": "heal", "source_guid": "42", "target_guid": "42", "spell_id": 105708}
            self.log.events = [dict(common, sequence=4), dict(common, sequence=5, source_guid="12"),
                               dict(common, sequence=6, effective_amount=100)]
            self.world.play.combat.auras[42] = {1: (5, {"spell_id": 105708, "caster_guid": "42"}),
                                                2: (5, {"spell_id": 999, "caster_guid": "42"})}
            return {"status": "executed", "spell_id": 105708, "consumed": 1}

        confirm.side_effect = used
        result = self.call("consume", str(GUID), "confirm=1")
        self.assertEqual(confirm.call_args.args[1:], (255, 23, GUID, 76097))
        self.assertEqual((result["status"], result["selected_stack_after"]), ("executed", 1))
        self.assertEqual((result["resources_before"]["health"], result["resources_after"]["health"]), (100, 200))
        self.assertEqual([row["sequence"] for row in result["healing_events"]], [6])
        self.assertEqual([row["spell_id"] for row in result["applied_auras"]], [105708])
