import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import merchant


class MerchantTests(unittest.TestCase):
    def test_purchase_reply_preserves_slot_count_and_signed_stock(self):
        payload = b"\x28\xf0" + struct.pack("<Ii", 5, -1) + b"\x35" + struct.pack("<I", 7)
        self.assertEqual(merchant.decode_purchase(ByteReader(payload)), (0xF100000000000034, 7, 5, -1))

    def test_purchase_requires_matching_reply_and_inventory_and_copper_updates(self):
        npc = SimpleNamespace(guid=25, entry=6740)
        offer = {"entry": 159, "slot": 1, "price_copper": 23}
        replies = {merchant.BOUGHT: (25, 1, 5, -1)}
        count, balance = 21, 200
        player = SimpleNamespace(item_count=lambda _: count, me=lambda: SimpleNamespace(u64=lambda _: balance))
        world = SimpleNamespace(play=player, char_guid=81, send_packet=Mock(), inventory_failure=None,
                                npc_services=SimpleNamespace(replies=replies))

        def wait(predicate, _timeout):
            nonlocal count, balance
            self.assertNotIn(merchant.BOUGHT, replies)
            replies[merchant.BOUGHT] = (25, 2, 5, -1)
            self.assertFalse(predicate())
            replies[merchant.BOUGHT] = (25, 1, 5, -1)
            self.assertFalse(predicate())
            count += 5
            self.assertFalse(predicate())
            balance -= 23
            self.assertTrue(predicate())

        player._wait = wait
        result = merchant.purchase(world, BitWriter, npc, offer, 5, 0, 5)
        self.assertEqual((result["status"], result["gained"], result["spent_copper"]), ("bought", 5, 23))
        opcode, packet = world.send_packet.call_args.args
        self.assertEqual(opcode, merchant.BUY)
        self.assertEqual(struct.unpack_from("<IIII", packet), (255, 5, 159, 1))

    def test_extended_purchase_waits_for_materials_and_currency_debits(self):
        npc = SimpleNamespace(guid=25, entry=49701)
        offer = {"entry": 68689, "slot": 31, "price_copper": 0, "bundle_count": 2, "extended_cost": 3934}
        cost = {"items": [{"id": 3300, "count": 2}], "currencies": [
            {"id": 392, "raw_amount": 125, "season_earned": False},
            {"id": 390, "raw_amount": 300, "season_earned": True},
        ]}
        records = {("item-extended-cost", 3934): cost, ("item", 3300): {"name": "Rabbit's Foot"},
                   ("currency", 392): {"name": "Honor Points", "precision": 100},
                   ("currency", 390): {"name": "Conquest Points", "precision": 100}}
        counts = {68689: 0, 3300: 9}
        observations = {392: (5, 0)}
        replies = {}
        world = SimpleNamespace(
            play=SimpleNamespace(item_count=counts.__getitem__, me=lambda: SimpleNamespace(u64=lambda _: 21)),
            char_guid=81, send_packet=Mock(), inventory_failure=None, npc_services=SimpleNamespace(replies=replies),
            client_catalog=SimpleNamespace(lookup=lambda kind, entry: records.get((kind, entry))),
            currency_wallet=SimpleNamespace(observation=observations.__getitem__),
        )
        details = merchant.describe_offer(world, dict(offer, type=1))["cost"]
        self.assertEqual(details["currencies"][0]["amount"], 1.25)
        self.assertTrue(details["currencies"][1]["season_earned"])

        def wait(predicate, _timeout):
            replies[merchant.BOUGHT] = (25, 31, 4, -1)
            counts[68689] += 4
            self.assertFalse(predicate())
            counts[3300] -= 4
            self.assertFalse(predicate())
            observations[392] = (2, 1)
            self.assertTrue(predicate())

        world.play._wait = wait
        result = merchant.purchase(world, BitWriter, npc, offer, 4, 0, 5)
        self.assertEqual((result["status"], result["gained"], result["spent_copper"], result["cost_verified"]),
                         ("bought", 4, 0, True))
        self.assertEqual(result["spent_materials"], [{"id": 3300, "name": "Rabbit's Foot", "count": 4}])
        self.assertEqual(result["spent_currencies"], [{"id": 392, "name": "Honor Points", "amount": 3}])

    def test_missing_cost_table_keeps_an_observed_purchase_successful(self):
        npc = SimpleNamespace(guid=25, entry=49701)
        offer = {"entry": 68689, "slot": 31, "price_copper": 0, "bundle_count": 2, "extended_cost": 3934}
        item_count, replies = 0, {}
        world = SimpleNamespace(
            play=SimpleNamespace(item_count=lambda _: item_count, me=lambda: SimpleNamespace(u64=lambda _: 21)),
            char_guid=81, send_packet=Mock(), inventory_failure=None, npc_services=SimpleNamespace(replies=replies),
            client_catalog=SimpleNamespace(lookup=Mock(side_effect=FileNotFoundError)),
        )

        def wait(predicate, _timeout):
            nonlocal item_count
            replies[merchant.BOUGHT] = (25, 31, 2, -1)
            item_count = 2
            self.assertTrue(predicate())

        world.play._wait = wait
        with self.assertRaisesRegex(ValueError, "whole bundle of 2"):
            merchant.purchase(world, BitWriter, npc, offer, 1, 0, 5)
        world.send_packet.assert_not_called()
        result = merchant.purchase(world, BitWriter, npc, offer, 2, 0, 5)
        self.assertEqual((result["status"], result["gained"], result["cost_verified"]), ("bought", 2, False))
        self.assertIsNone(result["spent_currencies"])

    def test_missing_vendor_requirements_has_a_machine_readable_reason(self):
        world = SimpleNamespace(inventory_failure=(68, (0, 0)))
        self.assertEqual(merchant._inventory_error(world),
                         {"inventory_error": 68, "inventory_reason": "missing_vendor_requirements"})

    def test_sell_failure_keeps_item_and_vendor_guids_distinct(self):
        # An error for item 0x11 and vendor 0xf100000000000034.
        payload = bytes((0x00, 0x85, 2, 0x35, 0x10, 0xf0))
        self.assertEqual(merchant.decode_sell_failure(ByteReader(payload)), (2, 0xF100000000000034, 0x11))

    def test_partial_sale_recovers_count_omitted_by_the_realm(self):
        npc = SimpleNamespace(guid=25, entry=6740)
        source = (255, 28, 81, 159, 4)
        slot = (255, 74, 82, 159, None)
        balance = 60
        player = SimpleNamespace(
            inventory=lambda: [source],
            buyback_inventory=lambda: [],
            item_count=lambda _: source[4],
            me=lambda: SimpleNamespace(u64=lambda _: balance, u32=lambda _: 2),
        )
        world = SimpleNamespace(play=player, send_packet=Mock(), inventory_failure=None,
                                client_catalog=SimpleNamespace(lookup=lambda *_: None),
                                npc_services=SimpleNamespace(replies={}, buyback_counts={}))

        def wait_for_sale(predicate, _timeout):
            nonlocal balance, source
            self.assertIsNone(predicate())
            source = (255, 28, 81, 159, 2)
            balance += 2
            player.buyback_inventory = lambda: [slot]
            self.assertIsNotNone(predicate())

        player._wait = wait_for_sale
        result = merchant.sell_stack(world, BitWriter, npc, 255, 28, 2, 0, 0)
        self.assertEqual((result["status"], result["buyback_slot"]), ("sold", 74))
        recovered = merchant._buyback_rows(world, 0)
        self.assertEqual((recovered[0]["count"], recovered[0]["price_copper"]), (2, 2))
