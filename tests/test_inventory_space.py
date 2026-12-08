from types import SimpleNamespace
import unittest

from wowcli.gameplay import inventory, merchant


class InventorySpaceTests(unittest.TestCase):
    def test_backpack_and_equipped_bag_use_actual_slots(self):
        ranges = {255: range(23, 39), 19: range(6)}
        player = SimpleNamespace(carried_slot_range=ranges.get)
        # The first GUID is already in a slot even as its item object is arriving.
        carried = [(255, 23, 11, 0, 1), (19, 1, 30, 117, 20), (255, 38, 12, 6948, 1)]
        space = inventory.carried_space(player, carried, {19: 21, 67: 34})

        self.assertEqual(space, {"capacity": 22, "used": 3, "free": 19, "containers": [
            {"bag": 255, "name": "backpack", "capacity": 16, "used": 2, "free": 14,
             "empty_slots": list(range(24, 38))},
            {"bag": 19, "name": "bag1", "capacity": 6, "used": 1, "free": 5,
             "empty_slots": [0, 2, 3, 4, 5]},
        ]})

    def test_equipped_bag_with_unobserved_capacity_keeps_totals_unknown(self):
        ranges = {255: range(23, 39), 19: range(0)}
        player = SimpleNamespace(carried_slot_range=ranges.get)
        space = inventory.carried_space(player, [(255, 23, 11, 6948, 1)], {19: 21})

        self.assertEqual((space["capacity"], space["used"], space["free"]), (None, None, None))
        self.assertEqual(space["containers"][0]["free"], 15)
        self.assertIsNone(space["containers"][1]["empty_slots"])

    def test_inventory_error_keeps_raw_code_and_distinguishes_storage(self):
        cases = {4: "bag_full", 50: "inventory_full", 51: "bank_full", 255: "unknown"}
        for code, reason in cases.items():
            with self.subTest(code=code):
                world = SimpleNamespace(inventory_failure=(code, (0, 0)))
                self.assertEqual(merchant._inventory_error(world),
                                 {"inventory_error": code, "inventory_reason": reason})
