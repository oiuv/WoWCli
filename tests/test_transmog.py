import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import equipment, item_prices, item_templates, transmog, void_storage


NPC_GUID = 0xF130004500230001


class TransmogTests(unittest.TestCase):
    def test_apply_and_reset_requests_have_distinct_source_fields(self):
        source = transmog.Source(0x400000B2000000A1, 82437, "inventory")
        applied = transmog.encode_request(BitWriter, NPC_GUID, 4, source)
        removed = transmog.encode_request(BitWriter, NPC_GUID, 4)
        self.assertEqual(applied, bytes.fromhex("5400002e1c 04000000 05420100 00224431f0 b3a041"))
        self.assertEqual(removed, bytes.fromhex("54000026 04000000 00000000 00224431f0"))

    def test_void_contents_preserve_appearance_guid_and_slot(self):
        raw = (bytes.fromhex("024008") + struct.pack("<II", 0, 82439) + b"\xbd"
               + struct.pack("<iI", -178, 3) + b"\x0b" + struct.pack("<I", 40))
        self.assertEqual(void_storage.decode_contents(ByteReader(raw)), [
            {"guid": str(0xABC), "entry": 82439, "slot": 3, "upgrade_id": 0, "creator_guid": "0",
             "random_property_id": -178, "suffix_factor": 40},
        ])

    def test_reject_an_incompatible_appearance_source_before_sending(self):
        target = item_templates.ItemTemplate("Robe", (0, 0, 0), 0, 0, ((5, 10),),
                                             quality=4, inventory_type=20)
        donor = item_templates.ItemTemplate("Tunic", (0, 0, 0), 0, 0, quality=3, inventory_type=5)
        cloth = item_templates.ItemAppearance(4, 1, 100)
        leather = item_templates.ItemAppearance(4, 2, 200)
        self.assertTrue(transmog.compatible(target, cloth, donor, cloth))
        self.assertFalse(transmog.compatible(target, cloth, donor, leather))

    def test_service_price_uses_float_factors_and_copper_minimum(self):
        template = item_templates.ItemTemplate("Robe", (0, 0, 0), 0, 0, quality=4, price_variance=1,
                                               price_random=1, buy_count=1, inventory_type=20, item_level=489)
        kind = item_templates.ItemAppearance(4, 1, 102)
        factors = {("price-quality", 5, 1): 2, ("price-base", 489, 2): 75000,
                   ("price-armor", 5, 1): 2, ("price-class", 4, 2): 0.2}
        catalog = SimpleNamespace(item_price_factor=lambda *key: factors[key])
        self.assertEqual(item_prices.equipment_service_price(catalog, template, kind), 60000)
        normal = item_templates.ItemTemplate("Shirt", (0, 0, 0), 0, 0,
                                             flags2=item_prices.NORMAL_PRICE, sell_price=700)
        self.assertEqual(item_prices.equipment_service_price(catalog, normal, kind), 10000)

    def test_set_checks_combined_cost_and_stops_after_unconfirmed_slot(self):
        player = SimpleNamespace(money_copper=Mock(return_value=10), is_dead=lambda: False,
                                 goto_object=Mock(return_value=object()))
        world = SimpleNamespace(play=player, void_storage=SimpleNamespace(items=()), emit=Mock())
        targets = [
            equipment.OwnedItem(8 + slot, SimpleNamespace(item_modifier=lambda _: 0), 255, slot, 1)
            for slot in (4, 7)
        ]
        source = transmog.Source(15, 100, "inventory")
        plan = [(target, source, 0, 6) for target in targets]
        args = ["54442", "chest=15", "feet=15", "confirm=1"]
        with patch.object(transmog, "_set_plan", return_value=plan), patch.object(transmog, "apply") as apply:
            transmog.execute_set(world, None, None, (0, 0, 0, 0), args)
            apply.assert_not_called()
            player.money_copper.return_value = 12
            with patch.object(transmog, "equipped_target", return_value=targets[0]), \
                    patch.object(transmog, "item_source", return_value=source):
                apply.return_value = {"status": "unconfirmed"}
                transmog.execute_set(world, None, None, (0, 0, 0, 0), args)
            apply.assert_called_once()

    def test_insufficient_funds_prevent_a_request(self):
        source = transmog.Source(2, 82437, "inventory")
        target = equipment.OwnedItem(1, SimpleNamespace(item_modifier=lambda _: 0), 255, 4, 1)
        player = SimpleNamespace(money_copper=lambda: 9999)
        world = SimpleNamespace(play=player, send_packet=Mock())
        npc = SimpleNamespace(guid=NPC_GUID, entry=43724)
        result = transmog.apply(world, BitWriter, target, npc, source, 0, 10000)
        self.assertEqual(result["status"], "insufficient_money")
        world.send_packet.assert_not_called()
