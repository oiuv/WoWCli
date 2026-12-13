import struct
from types import SimpleNamespace
import unittest

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import inventory, item_limits


class ItemLimitTests(unittest.TestCase):
    def test_category_table_and_held_or_equipped_limit(self):
        catalog = ClientCatalog()
        strings = b"\0Test\0"
        header = struct.pack("<4s4I", b"WDBC", 2, 4, 16, len(strings))
        records = struct.pack("<8I", 3, 1, 1, 0, 44, 1, 2, 1)
        catalog.tables["item-limit"] = ClientTable(header + records + strings), "ItemLimitCategory.dbc"
        self.assertIsNone(item_limits.definition(catalog, 0))
        self.assertEqual(item_limits.definition(catalog, 404)["status"], "not_found")
        have = item_limits.definition(catalog, 3)
        equip = item_limits.definition(catalog, 44)
        self.assertEqual((have["name"], have["mode"], equip["mode"]), ("Test", "have", "equip"))
        templates = {5: SimpleNamespace(limit_category_id=3), 6: SimpleNamespace(limit_category_id=44)}
        self.assertEqual(item_limits.conflict(have, templates, {12: 5}, 13)["reason"], "item_limit_category")
        self.assertIsNone(item_limits.conflict(equip, templates, {10: 6, 19: 6}, 11))
        self.assertIsNone(item_limits.conflict(equip, templates, {10: 6, 11: 6}, 10))
        self.assertEqual(item_limits.conflict(equip, templates, {10: 6, 11: 6}, 0)["conflicting_slots"],
                         ["finger1", "finger2"])

    def test_quantity_limit_rejections(self):
        for code, reason in ((67, "unique_equipped"), (75, "equipped_category_limit"),
                             (84, "carried_category_limit"), (85, "socketed_category_limit"),
                             (89, "equipped_category_limit")):
            self.assertEqual(inventory.failure_details(code)["inventory_reason"], reason)
