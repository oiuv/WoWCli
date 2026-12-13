import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import bag_space, currencies, merchant, services


class VendorPreviewTests(unittest.TestCase):
    def setUp(self):
        self.shop = services.NpcServices()
        self.offer = {"slot": 1, "type": 1, "entry": 159, "stock": -1, "price_copper": 23,
                      "bundle_count": 5, "extended_cost": None}
        self.page = {"revision": 9, "guid": "66", "offers": [self.offer]}
        self.shop.replies[services.VENDOR_LIST] = self.page
        vendor = SimpleNamespace(guid=66, kind="unit", entry=295, position=lambda: (2., 0., 0.),
                                 alive=lambda: True, u32=lambda _: merchant.VENDOR_FLAG)
        play = SimpleNamespace(objs={66: vendor}, money_copper=lambda: 30, item_count=lambda _: 2)
        self.world = SimpleNamespace(play=play, npc_services=self.shop, pos=(0, 0, 0), emit=Mock(), send_packet=Mock())
        self.space = {"name": "Water", "carried_count": 5, "fits": True, "reason": None, "additional_capacity": 15}
        stub = patch.object(bag_space, "estimate", return_value=self.space)
        self.estimate = stub.start()
        self.addCleanup(stub.stop)

    def preview(self, *args):
        self.assertTrue(cli.run_play_verb(self.world, None, "buy", ["295", "159", "preview=1", *args]))
        self.assertEqual(self.world.emit.call_args.args, ("vendor_buy",))
        self.world.send_packet.assert_not_called()
        self.assertIs(self.shop.replies[services.VENDOR_LIST], self.page)
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertFalse(result["request_sent"])
        return result

    def test_preview_preserves_a_chosen_spawn_and_rejects_a_different_one(self):
        self.assertIn("guid=66", self.preview("guid=66", "count=5")["buy_command"])
        with self.assertRaisesRegex(ValueError, "different merchant"):
            self.preview("guid=67")
        self.estimate.assert_called_once()

    def test_preview_keeps_the_shop_open_and_quotes_only_the_observed_slot(self):
        row = self.preview("count=5")
        self.assertEqual((row["status"], row["estimated_copper"], row["balance_copper"]), ("preview", 23, 30))
        self.assertEqual(row["buy_command"], "buy 295 159 slot=1 count=5 revision=9")
        self.estimate.assert_called_once_with(self.world, cli.BitWriter, cli.UF_PLAYER_INV_SLOTS, 159, 5)
        self.assertEqual(self.preview("count=1")["estimated_copper"], 4)
        with self.assertRaisesRegex(ValueError, "page changed"):
            self.preview("revision=8")

    def test_report_multiple_shortages_and_never_suggest_a_blocked_order(self):
        self.offer["stock"] = 2
        self.space.update(fits=False, additional_capacity=0, reason="inventory_full")
        result = self.preview("count=10")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["problems"], ["inventory_full", "insufficient_stock", "insufficient_money"])
        self.assertNotIn("buy_command", result)

    def test_extended_price_uses_bundles_and_missing_records_prevent_guesses(self):
        self.offer.update(extended_cost=10, price_copper=0)
        wallet = self.world.currency_wallet = currencies.CurrencyWallet()
        wallet.received = True
        records = {("currency", 777): {"precision": 1, "name": "Coins"}}
        self.world.client_catalog = SimpleNamespace(lookup=lambda k, entry: records.get((k, entry)))
        self.assertEqual(self.preview()["reason"], "whole_bundles_required")
        self.assertEqual(self.preview("count=10")["reason"], "missing_cost")
        records["item-extended-cost", 10] = {"items": [{"id": 500, "count": 1}], "currencies": [
            {"id": 777, "raw_amount": 5, "season_earned": False},
        ]}
        result = self.preview("count=10")
        self.assertEqual(result["reason"], "insufficient_payment")
        self.assertEqual(result["materials"][0]["need"], 2)
        self.assertEqual(result["currencies"][0]["need"], 10)
        wallet.currencies[777] = currencies.Currency(balance=10)
        self.assertEqual(self.preview("count=10")["status"], "preview")

    def test_detect_shop_changed_during_item_lookups(self):
        def replace_page(*args):
            self.shop.replies[services.VENDOR_LIST] = dict(self.page, revision=10)
            return self.space

        self.estimate.side_effect = replace_page
        with self.assertRaisesRegex(ValueError, "page changed"):
            self.preview()
        self.world.send_packet.assert_not_called()
