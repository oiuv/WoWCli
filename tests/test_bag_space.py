import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay.item_templates import ItemAppearance, ItemTemplate, ItemTemplates


def template(**fields):
    return ItemTemplate("Example", (0, 0, 0), 0, 0, **fields)


class BagSpaceTests(unittest.TestCase):
    def setUp(self):
        self.carried = [(255, 23, 1, 2447, 18), (255, 24, 2, 2840, 20)]
        self.worn = [(255, 19, 3, 22250, 1)]
        self.bank = []
        self.slots = {255: range(23, 25), 19: range(12)}
        self.me = SimpleNamespace(u64=lambda _: 0)
        player = SimpleNamespace(me=lambda: self.me, inventory=lambda: self.carried, objs={},
                                 bank_inventory=lambda: self.bank, equipped_inventory=lambda: self.worn,
                                 carried_slot_range=lambda bag: self.slots[bag])
        items = self.templates = ItemTemplates()
        items.fetch = Mock()
        items.appearances[22250] = ItemAppearance(1, 2, 0)
        items.records = {2447: template(stack_size=20, bag_family=0x20),
                         2840: template(stack_size=20, bag_family=0x400),
                         22250: template(stack_size=1)}
        self.world = SimpleNamespace(play=player, emit=Mock(), item_templates=items, client_catalog=Mock())

    def check_space(self, request):
        cli.run_verb(self.world, None, "bag-space " + request, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("bag_space",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_herb_bag_adds_herb_slots_and_excludes_mining_supplies(self):
        herbs = self.check_space("2447 count=242")
        self.assertTrue(herbs["fits"])
        self.assertEqual((herbs["compatible_free_slots"], herbs["additional_capacity"]), (12, 242))
        self.assertEqual(herbs["partial_stacks"], [{"bag": 255, "slot": 23, "count": 18, "room": 2}])
        self.assertFalse(self.check_space("2447 count=243")["fits"])
        bars = self.check_space("2840")
        self.assertEqual((bars["additional_capacity"], bars["reason"]), (0, "inventory_full"))
        self.assertFalse(bars["containers"][1]["accepts"])
        self.assertEqual(bars["containers"][1]["kind"], "herbs")

    def test_ordinary_bags_and_partial_stacks_work_with_no_free_backpack_slot(self):
        self.templates.appearances[22250] = ItemAppearance(1, 0, 0)
        self.carried.append((19, 4, 4, 2840, 17))
        self.assertEqual(self.check_space("2840")["additional_capacity"], 223)
        self.worn.clear()
        self.carried.pop()
        self.assertEqual(self.check_space("2447 count=2")["additional_capacity"], 2)

    def test_personal_limit_includes_worn_and_banked_items(self):
        self.templates.records[2447] = template(stack_size=20, bag_family=32, max_count=22)
        self.bank.append((255, 39, 7, 2447, 2))
        self.worn.append((255, 0, 8, 2447, 1))
        result = self.check_space("2447 count=2")
        self.assertEqual((result["carried_count"], result["additional_capacity"]), (18, 1))
        self.assertEqual(result["limits"], [{"reason": "item_limit", "maximum": 22, "owned": 21}])
        self.assertEqual(result["reason"], "item_limit")

    def test_shared_possession_limit_counts_other_items_but_equipped_only_does_not(self):
        self.templates.records[9] = template(stack_size=1, limit_category_id=3)
        self.templates.records[10] = template(stack_size=1, limit_category_id=3)
        self.slots[255] = range(23, 26)
        self.bank.append((67, 0, 8, 10, 1))
        self.world.client_catalog.lookup.return_value = {"id": 3, "maximum": 1, "mode": "have"}
        result = self.check_space("9")
        self.assertEqual((result["fits"], result["reason"]), (False, "carried_category_limit"))
        self.world.client_catalog.lookup.return_value["mode"] = "equip"
        self.assertTrue(self.check_space("9")["fits"])
        self.world.client_catalog.lookup.return_value = None
        self.assertIsNone(self.check_space("9")["fits"])

    def test_incomplete_container_and_unknown_items_do_not_invent_capacity(self):
        self.slots[19] = range(0)
        self.assertIsNone(self.check_space("2447")["slot_capacity"])
        self.assertEqual(self.check_space("2840")["additional_capacity"], 0)
        self.carried[0] = (255, 23, 1, 0, 1)
        self.assertIsNone(self.check_space("2840")["fits"])

    def test_invalid_arguments_do_not_fetch_templates(self):
        for args in ("", "0", "7 2", "7 count=0", "7 count=-1", "7 count=2 count=3", "one"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.check_space(args)
        self.templates.fetch.assert_not_called()
