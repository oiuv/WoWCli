import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import currencies, merchant, services, vendor_exchange
from wowcli.packet import ByteReader


class ExchangeTests(unittest.TestCase):
    def setUp(self):
        self.wallet = currencies.CurrencyWallet()
        self.wallet.received = True
        self.wallet.currencies[777] = currencies.Currency(balance=3000)
        self.vendor = SimpleNamespace(guid=213, kind="unit", entry=73305, position=lambda: (1., 0., 0.),
                                      alive=lambda: True, u32=lambda _: merchant.VENDOR_FLAG)
        self.page = {"revision": 8, "guid": "213", "offers": [
            {"slot": 5, "type": 1, "entry": 752},
            {"slot": 13, "type": 2, "entry": 752, "bundle_count": 1, "price_copper": 0, "extended_cost": 5224},
        ]}
        self.shop = services.NpcServices()
        self.shop.replies[services.VENDOR_LIST] = self.page
        self.records = {
            ("currency", 752): {"name": "Rune", "precision": 1, "total_cap_raw": 20, "week_cap_raw": 0},
            ("currency", 777): {"name": "Coin", "precision": 1},
            ("item-extended-cost", 5224): {"items": [], "currencies": [
                {"id": 777, "raw_amount": 1000, "season_earned": False}]},
        }
        self.world = SimpleNamespace(play=SimpleNamespace(objs={213: self.vendor}, _wait=Mock()),
                                     client_catalog=SimpleNamespace(lookup=lambda k, i: self.records.get((k, i))),
                                     currency_wallet=self.wallet, npc_services=self.shop, inventory_failure=None,
                                     char_guid=25, pos=(0., 0., 0.), send_packet=Mock(), emit=Mock())

    def exchange(self, *args):
        return vendor_exchange.exchange(self.world, 1, ["752", *args])

    def update(self, cid, balance):
        data = struct.pack("<IIIB", cid, 0, balance, 0)
        self.wallet.receive(self.world, currencies.UPDATE, ByteReader(data))

    def test_preview_reports_scaled_cost_and_confirmation_waits_for_both_updates(self):
        preview = self.exchange("bundles=2")
        self.assertEqual((preview["status"], preview["amount"], preview["balance_before"]), ("preview", 2, 0))
        self.assertEqual(preview["currencies"], [{"id": 777, "name": "Coin", "need": 2000, "have": 3000}])
        self.world.send_packet.assert_not_called()

        def answer(done, timeout):
            self.assertFalse(done())
            self.update(752, 2)
            self.assertFalse(done())
            self.update(777, 1000)
            self.assertTrue(done())

        self.world.play._wait.side_effect = answer
        result = self.exchange(*preview["confirm_command"].split()[2:])
        self.assertEqual((result["status"], result["gained"], result["balance_after"]), ("exchanged", 2, 2))
        self.assertEqual(result["spent_currencies"][0]["amount"], 2000)
        opcode, body = self.world.send_packet.call_args.args
        self.assertEqual(opcode, merchant.BUY)
        self.assertEqual(struct.unpack_from("<4I", body), (255, 2, 752, 13))
        self.assertEqual(body[16] >> 2 & 3, 2)
        with self.assertRaisesRegex(ValueError, "no current vendor"):
            self.exchange("revision=8", "confirm=1")
        self.world.send_packet.assert_called_once()

    def test_partial_wallet_changes_are_not_confirmation_and_failure_does_not_reuse_old_errors(self):
        self.world.inventory_failure = (68, (0, 0))
        self.world.play._wait.side_effect = lambda done, timeout: self.update(777, 2000)
        result = self.exchange("revision=8", "confirm=1")
        self.assertEqual(result["status"], "unconfirmed")
        self.assertTrue(result["cost_verified"])
        self.assertEqual(result["gained"], 0)
        self.shop.replies[services.VENDOR_LIST] = self.page
        self.world.play._wait.side_effect = lambda done, timeout: setattr(self.world, "inventory_failure", (68, (0, 0)))
        result = self.exchange("revision=8", "confirm=1")
        self.assertEqual((result["status"], result["inventory_reason"]), ("rejected", "missing_vendor_requirements"))

    def test_refuse_a_partial_gain_or_unverifiable_payment(self):
        for currency, reason in [(currencies.Currency(balance=19), "currency_cap"),
                                 (currencies.Currency(balance=3, week_earned=4, week_limit=5), "weekly_cap"),
                                 (currencies.Currency(week_limit=5), "balance_unknown")]:
            self.wallet.currencies[752] = currency
            data = self.exchange("bundles=2", "revision=8", "confirm=1")
            self.assertEqual((data["status"], data["reason"], data["request_sent"]), ("blocked", reason, False))
        self.wallet.currencies.clear()
        self.assertEqual(self.exchange()["reason"], "insufficient_payment")
        self.wallet.received = False
        self.assertEqual(self.exchange()["reason"], "balance_unknown")
        self.records.clear()
        self.assertEqual(self.exchange()["reason"], "missing_currency_data")
        self.world.send_packet.assert_not_called()

    def test_exchange_carries_the_selected_merchant_into_confirmation(self):
        result = self.exchange("guid=213")
        self.assertIn("guid=213", result["confirm_command"])
        with self.assertRaisesRegex(ValueError, "different merchant"):
            self.exchange("guid=214", "revision=8", "confirm=1")
        self.world.send_packet.assert_not_called()

    def test_only_a_confirmed_matching_page_can_be_used(self):
        for line in ("confirm=1", "revision=7 confirm=1", "slot=5", "confirm=0", "bundles=0", "bundles=256",
                     "slot=13 slot=13", "revision=8 commit=1"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.exchange(*line.split())
        self.world.send_packet.assert_not_called()
