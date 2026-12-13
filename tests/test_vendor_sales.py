import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import merchant, vendor_sales as sales


class VendorSalesTests(unittest.TestCase):
    def setUp(self):
        self.carried = []
        self.objects = {}
        self.templates = SimpleNamespace(records={}, appearances={}, fetch=Mock())
        self.play = SimpleNamespace(char_class=1, inventory=lambda: self.carried, objs=self.objects, quest_log=lambda: {})
        self.world = SimpleNamespace(play=self.play, item_templates=self.templates, npc_services=Mock(),
                                     quest_discovery=SimpleNamespace(quests={}, prime_quests=Mock()), emit=Mock())
        self.approach = Mock(return_value=SimpleNamespace(entry=123, guid=201))
        self.add(7073, 20)
        self.add(7073, 4)
        self.add(7074, 3)
        self.add(2589, 4, quality=1)

    def add(self, entry, count, quality=0, price=6, kind=15, flags=0, broken=False, bonding=0):
        guid = (1 << 62) + len(self.carried)
        self.carried.append((255, 23 + len(self.carried), guid, entry, count))
        fields = {cli.UF_ITEM_DYNAMIC_FLAGS: flags, cli.UF_ITEM_DURABILITY: 0, cli.UF_ITEM_MAX_DURABILITY: int(broken)}
        self.objects[guid] = SimpleNamespace(entry=entry, u32=fields.__getitem__)
        self.templates.records[entry] = SimpleNamespace(name=str(entry), quality=quality, bonding=bonding, sell_price=price)
        self.templates.appearances[entry] = SimpleNamespace(item_class=kind)

    @staticmethod
    def selection(arguments):
        args = arguments.split()
        return sales.parse(args, *cli._kv_split(args))

    def plan(self, request):
        fields = (cli.UF_ITEM_DYNAMIC_FLAGS, cli.UF_ITEM_DURABILITY, cli.UF_ITEM_MAX_DURABILITY)
        return sales.plan(self.world, cli.BitWriter, request, fields)

    def perform(self, request, rows):
        return sales.execute(self.world, cli.BitWriter, cli.packed_guid, request, rows, self.approach, 3, 4)

    def test_requires_one_explicit_mode_and_valid_options(self):
        for args in ("", "123", "123 all junk", "123 items=1 all", "123 junk except=",
                     "123 all previe=1", "123 junk preview=no", "123 all preview=1 preview=0", "123 items=0,-1"):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "usage"):
                self.selection(args)

    def test_selected_spawn_must_match_before_selling_the_first_stack(self):
        request = self.selection("123 junk guid=202")
        with self.assertRaisesRegex(ValueError, "selected merchant"):
            self.perform(request, self.plan(request))
        self.world.npc_services.open_vendor.assert_not_called()
        preview = self.selection("123 junk guid=202 preview=1")
        self.assertEqual(self.perform(preview, self.plan(preview))["requested_guid"], "202")
        self.approach.assert_called_once()

    def test_preview_including_dead_player_cannot_move_or_sell(self):
        self.play.is_dead = lambda: True
        self.play.corpse_run = Mock()
        self.play.ok = Mock()
        cli.run_play_verb(self.world, None, "sell", ["123", "junk", "except=7074", "preview=1"])
        self.play.corpse_run.assert_not_called()
        self.world.npc_services.open_vendor.assert_not_called()
        self.assertEqual(self.world.emit.call_args.args, ("vendor_sales",))
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["estimated_copper"], result["received_copper"]), ("preview", 144, 0))
        self.assertEqual([r["count"] for r in result["items"]], [20, 4])

    def test_junk_protects_quest_items_and_unavailable_stacks(self):
        for i, options in enumerate(({"price": 0}, {"kind": 12}, {"bonding": 4}, {"flags": sales.WRAPPED},
                                     {"flags": sales.REFUNDABLE}, {"broken": True}, {})):
            self.add(100 + i, 1, **options)
        self.play.quest_log = lambda: {14: {}}
        with self.assertRaisesRegex(ValueError, "quest 14"):
            self.plan(self.selection("123 junk"))
        self.world.quest_discovery.quests[14] = {
            "found": True, "source_item": 106,
            "objectives": [{"type": 1, "object": 7074}, {"type": 0, "object": 7073}]}
        self.assertEqual([r["entry"] for r in self.plan(self.selection("123 junk"))], [7073, 7073])

    def test_explicit_selection_respects_exclusions_and_skips_an_empty_vendor_visit(self):
        self.assertEqual([r["entry"] for r in self.plan(self.selection("123 all except=7073"))], [7074, 2589])
        request = self.selection("123 items=2589,7074 except=7074")
        self.assertEqual([r["entry"] for r in self.plan(request)], [2589])
        empty = self.selection("123 items=9000")
        self.assertEqual(self.perform(empty, self.plan(empty))["status"], "empty")
        self.approach.assert_not_called()

    @patch.object(merchant, "sell_stack")
    def test_stops_when_a_slot_changes_or_item_quantity_changes(self, sell):
        request = self.selection("123 junk")
        for field in (1, 2, 3, 4):
            rows = self.plan(request)
            values = list(self.carried[0])
            values[field] += 1
            self.carried[0] = tuple(values)
            self.assertEqual(self.perform(request, rows)["status"], "inventory_changed")
            self.carried[0] = (255, 23, 1 << 62, 7073, 20)
        sell.assert_not_called()

    @patch.object(merchant, "sell_stack")
    def test_reports_only_confirmed_sales_and_stops_on_missing_receipt(self, sell):
        request = self.selection("123 junk")
        sell.side_effect = [{"status": "sold", "received_copper": 120}, {"status": "unconfirmed", "received_copper": 24}]
        result = self.perform(request, self.plan(request))
        self.assertEqual(result["status"], "unconfirmed")
        self.assertEqual((result["sold_stacks"], result["sold_count"], result["received_copper"]), (1, 20, 120))
        self.assertEqual(sell.call_count, 2)

    @patch.object(merchant, "sell_stack")
    def test_price_change_stops_subsequent_sales(self, sell):
        sell.return_value = {"status": "sold", "received_copper": 90}
        request = self.selection("123 junk")
        result = self.perform(request, self.plan(request))
        self.assertEqual((result["status"], result["received_copper"]), ("price_changed", 90))
        sell.assert_called_once()
