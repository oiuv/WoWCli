import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import repair, repair_prices


def table(row):
    data = struct.pack("<4s4I", b"WDBC", 1, len(row) // 4, len(row), 1) + row + bytes(1)
    return ClientTable(data), "fixture"


class RepairPriceTests(unittest.TestCase):
    def setUp(self):
        self.catalog = ClientCatalog()
        factors = [0] * 29
        factors[8], factors[22] = 4, 5
        self.catalog.tables.update({
            "durability-costs": table(struct.pack("<30I", 6, *factors)),
            "durability-quality": table(struct.pack("<If", 4, .8)),
            "faction-template": table(struct.pack("<14I", 12, 72, *([0] * 12))),
        })
        self.vendor = SimpleNamespace(entry=74, guid=119, u32=lambda field: 12 if field == 2 else repair.REPAIR_FLAG,
                                      alive=lambda: True)
        self.world = SimpleNamespace(client_catalog=self.catalog, play=Mock(), reputation=Mock(), send_packet=Mock(),
                                     item_templates=SimpleNamespace(records={}, appearances={}))
        self.world.reputation.for_faction.return_value = {"rank": "Friendly"}
        self.items = [
            {"entry": 13, "durability": 33, "max_durability": 40},
            {"entry": 14, "durability": 49, "max_durability": 55},
        ]
        for entry, kind, subclass in ((13, 2, 8), (14, 4, 1)):
            self.world.item_templates.records[entry] = SimpleNamespace(item_level=6, quality=1)
            self.world.item_templates.appearances[entry] = SimpleNamespace(item_class=kind, subclass=subclass)

    def test_merchant_discount_truncates_twice_on_each_item(self):
        result = repair_prices.quote(self.world, self.items, 41, self.vendor, 2)
        self.world.reputation.for_faction.assert_called_once_with(self.world, 72)
        self.assertEqual(result["discount_percent"], 5)
        self.assertEqual([r["estimated_copper"] for r in result["items"]], [20, 22])
        self.assertEqual(result["estimated_copper"], 42)
        self.assertFalse(result["estimated_affordable"])
        self.assertNotIn("estimated_copper", self.items[0])
        self.world.send_packet.assert_not_called()

    def test_base_prices_fall_back_to_local_items_without_requesting_data(self):
        self.world.item_templates.records.clear()
        self.world.item_templates.appearances.clear()
        self.catalog.lookup = Mock(return_value={"quality": 1, "item_level": 6})
        self.catalog.equipment_type = Mock(side_effect=[(2, 8, 1), (4, 1, 4)])
        result = repair_prices.quote(self.world, self.items, 46, None, 2)
        self.assertEqual(result["estimated_copper"], 46)
        self.assertTrue(result["estimated_affordable"])
        self.world.send_packet.assert_not_called()

    def test_missing_data_never_creates_a_partial_total(self):
        self.world.item_templates.records[13].item_level = 999
        result = repair_prices.quote(self.world, self.items, 999, self.vendor, 2)
        self.assertEqual([r["estimated_copper"] for r in result["items"]], [None, 22])
        self.assertIsNone(result["estimated_copper"])
        self.assertIsNone(result["estimated_affordable"])
        self.world.reputation.for_faction.return_value = None
        result = repair_prices.quote(self.world, self.items, 999, self.vendor, 2)
        self.assertIsNone(result["discount_percent"])
        self.assertIsNone(result["estimated_copper"])
        self.assertEqual(repair_prices.quote(self.world, [], 0, None, 2)["estimated_copper"], 0)

    def test_one_copper_minimum_and_single_precision_discount(self):
        self.world.reputation.for_faction.return_value = {"rank": "Honored"}
        self.catalog.repair_factors = Mock(side_effect=[(0, .8), (5, 1.0)])
        result = repair_prices.quote(self.world, self.items, 28, self.vendor, 2)
        self.assertEqual([r["estimated_copper"] for r in result["items"]], [1, 27])

    def test_preview_pins_the_vendor_and_checks_the_service(self):
        def nearest(entry, kinds, predicate):
            self.assertEqual((entry, kinds), (74, ("unit",)))
            return self.vendor if predicate(self.vendor) else None

        self.world.play.nearest.side_effect = nearest
        self.world.play.me.return_value.u64.return_value = 100
        with patch.object(repair, "read_items", return_value=self.items), patch.object(repair, "emit_data") as emit:
            repair.report_damage(self.world, ["74", "guid=119"], 1, 2, 3, (4, 5), 6)
            self.assertEqual(emit.call_args.args[2]["vendor_guid"], "119")
            with self.assertRaises(ValueError):
                repair.report_damage(self.world, ["74", "guid=120"], 1, 2, 3, (4, 5), 6)
            self.vendor.alive = lambda: False
            with self.assertRaises(ValueError):
                repair.report_damage(self.world, ["74"], 1, 2, 3, (4, 5), 6)
        self.world.play.goto_object.assert_not_called()
        self.world.send_packet.assert_not_called()

    def test_payment_rechecks_visibility_and_rejects_invalid_options(self):
        args = ["74", "chest", "guid=119"]
        order = repair.parse_order("repair-item", args, args[:2], {"guid": "119"})
        self.world.play.objs = {119: self.vendor}
        self.world.play.goto_object.return_value = self.vendor
        vendor, slot = repair.approach(self.world, "repair-item", args, order, 1, 10, 3)
        self.assertIs(vendor, self.vendor)
        self.assertEqual(slot, (255, 4))
        self.assertEqual(self.world.play.goto_object.call_args.kwargs["target_guid"], 119)
        self.world.play.objs.clear()
        with self.assertRaises(ValueError):
            repair.approach(self.world, "repair-item", args, order, 1, 10, 3)
        for option in ("guid=0", "guid=-3", "preview=1", "range=nan", "wait=-1"):
            with self.subTest(option=option), self.assertRaises(ValueError):
                repair.parse_order("repair", ["74", option], ["74"], dict([option.split("=")]))
        self.world.send_packet.assert_not_called()
