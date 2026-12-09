from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.client_data import ItemUpgradeRule
from wowcli.gameplay import equipment, item_templates, item_upgrades


RULES = {
    445: ItemUpgradeRule(108, 0, 0, 0, 0),
    446: ItemUpgradeRule(108, 4, 445, 396, 25000),
    447: ItemUpgradeRule(108, 8, 446, 396, 25000),
    453: ItemUpgradeRule(111, 0, 0, 0, 0),
    454: ItemUpgradeRule(111, 4, 445, 390, 75000),
}


class ItemUpgradeTests(unittest.TestCase):
    def test_packet_preserves_slot_bag_rule_and_both_guids(self):
        target = equipment.OwnedItem(0x400000B2000000A1, None, 255, 4, 1)
        raw = item_upgrades.encode_request(BitWriter, 0xF130004500230001, target, 446)
        self.assertEqual(raw, bytes.fromhex("04000000 ff000000 be010000 559a 41312200a044f0b3"))

    def test_preview_excludes_other_routes_and_displays_currency_precision(self):
        item = SimpleNamespace(entry=85990, item_modifier=lambda _: 445)
        target = equipment.OwnedItem(7, item, 255, 4, 1)
        template = item_templates.ItemTemplate("Robe", (0, 0, 0), 0, 0, item_level=489)
        catalog = SimpleNamespace(item_upgrade_rules=RULES, item_upgrade_roots={85990: 445},
                                  lookup=lambda *_: {"name": "Valor Points", "precision": 100})
        realm = SimpleNamespace(fetch=Mock(), records={85990: template})
        wallet = SimpleNamespace(received=True, observation=lambda _: (600, 0))
        world = SimpleNamespace(item_templates=realm, client_catalog=catalog, currency_wallet=wallet)
        state = item_upgrades.ItemUpgrades().options(world, BitWriter, target)
        self.assertEqual((state["current_item_level"], state["rank"], state["max_rank"]), (489, 0, 2))
        next_step, = state["options"]
        self.assertEqual((next_step["upgrade_id"], next_step["item_level"]), (446, 493))
        self.assertEqual(next_step["cost"], {"currency_id": 396, "currency": "Valor Points", "amount": 250,
                                            "raw_amount": 25000, "balance": 600, "affordable": True})
        item.item_modifier = lambda _: 447
        self.assertEqual(item_upgrades.ItemUpgrades().options(world, BitWriter, target)["status"], "maximum_upgrade")
        catalog.item_upgrade_rules = {476: ItemUpgradeRule(118, 0, 0, 0, 0)}
        catalog.item_upgrade_roots = {85990: 476}
        item.item_modifier = lambda _: 476
        self.assertEqual(item_upgrades.ItemUpgrades().options(world, BitWriter, target)["status"], "not_upgradeable")

    def test_currency_update_and_modifier_are_both_required_after_acceptance(self):
        feature = item_upgrades.ItemUpgrades()
        state = {"modifier": 445, "balance": 500, "sequence": 0}
        item = SimpleNamespace(item_modifier=lambda _: state["modifier"])
        wallet = SimpleNamespace(received=True, observation=lambda _: (state["balance"], state["sequence"]))
        world = SimpleNamespace(play=SimpleNamespace(objs={1: item}), currency_wallet=wallet, send_packet=Mock())
        target = equipment.OwnedItem(1, item, 255, 4, 1)
        npc = SimpleNamespace(guid=2, entry=3)
        before = {"current_upgrade_id": 445, "current_item_level": 489}
        option = {"upgrade_id": 446, "item_level": 493, "rank": 1, "cost": {"amount": 250, "currency_id": 396}}

        def wait(predicate, _):
            feature.receive(ByteReader(b"\x80"))
            state["modifier"] = 446
            self.assertFalse(predicate())
            state["balance"] -= 250
            self.assertFalse(predicate())
            state["sequence"] += 1
            self.assertTrue(predicate())

        world.play._wait = wait
        result = feature.apply(world, BitWriter, target, npc, before, option)
        self.assertEqual((result["status"], result["balance"], result["item_level"]), ("upgraded", 250, 493))

    def test_free_upgrade_only_requires_item_and_reply_and_insufficient_balance_sends_nothing(self):
        feature = item_upgrades.ItemUpgrades()
        item = SimpleNamespace(item_modifier=Mock(return_value=458))
        world = SimpleNamespace(play=SimpleNamespace(objs={1: item}), send_packet=Mock())
        target = equipment.OwnedItem(1, item, 255, 24, 1)
        npc = SimpleNamespace(guid=2, entry=3)
        before = {"current_upgrade_id": 458, "current_item_level": 500}
        option = {"upgrade_id": 459, "item_level": 504, "rank": 1,
                  "cost": item_upgrades.fee(world, ItemUpgradeRule(113, 4, 458, 0, 0))}

        def wait(predicate, _):
            feature.receive(ByteReader(b"\x80"))
            item.item_modifier.return_value = 459
            self.assertTrue(predicate())

        world.play._wait = wait
        result = feature.apply(world, BitWriter, target, npc, before, option)
        self.assertEqual(result["status"], "upgraded")
        world.send_packet.reset_mock()
        item.item_modifier.return_value = 458
        world.currency_wallet = SimpleNamespace(received=True, observation=lambda _: (200, 0))
        option["cost"] = {"amount": 250, "currency_id": 396}
        self.assertEqual(feature.apply(world, BitWriter, target, npc, before, option)["status"],
                         "insufficient_currency")
        world.send_packet.assert_not_called()
