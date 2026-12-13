import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import gossip, merchant, services, vendor_purchase
from wowcli.packet import BitWriter, ByteReader, packed_guid


class VendorPageTests(unittest.TestCase):
    def setUp(self):
        self.shop = services.NpcServices()
        self.npc = SimpleNamespace(guid=44, kind="unit", entry=295, position=Mock(return_value=(2, 0, 0)),
                                   alive=lambda: True, u32=lambda _: merchant.VENDOR_FLAG)
        play = SimpleNamespace(objs={44: self.npc}, goto_object=Mock(return_value=self.npc), face=Mock(),
                               _wait=lambda done, seconds: done())
        self.world = SimpleNamespace(play=play, npc_services=self.shop, send_packet=Mock(), pos=(0, 0, 0),
                                     client_catalog=SimpleNamespace(lookup=Mock(return_value={"name": "Ale"})))

    def receive(self, item=2595):
        bits = BitWriter()
        bits.bits(0, 5)
        bits.bits(1, 18)
        bits.bits(0b010, 3)  # no extended cost
        bits.bits(0b010, 3)  # low GUID byte
        body = struct.pack("<BiIIi5IB", 0, -1, 18, 1, -1, 100, 1, item, 0, 5, 44 ^ 1)
        self.shop.receive(services.VENDOR_LIST, ByteReader(bits.flush() + body))
        return self.shop.replies[services.VENDOR_LIST]

    def order(self, *args):
        pos = [a for a in args if "=" not in a]
        options = dict(a.split("=", 1) for a in args if "=" in a)
        order = vendor_purchase.parse(args, pos, options)
        return vendor_purchase.execute(self.world, BitWriter, packed_guid, order, args, 1, 2, 90, 15)

    @patch.object(merchant, "purchase", return_value={"status": "bought"})
    def test_selected_inventory_is_observed_and_purchased_without_opening_default(self, purchase):
        page = self.receive()
        convo = gossip.Conversation()
        convo.response, convo.source_guid = {}, 44
        convo.receive_window(services.VENDOR_LIST, page)
        self.assertEqual(convo.response["service"]["revision"], 1)
        shown = self.shop.vendor_list(self.world, packed_guid, 1, [])
        self.assertEqual(shown["source"], "observed")
        self.assertEqual(shown["revision"], page["revision"])
        self.assertEqual(shown["offers"][0]["name"], "Ale")
        result = self.order("295", "2595", "slot=5", "count=2", "revision=1")
        purchase.assert_called_once_with(self.world, BitWriter, self.npc, page["offers"][0], 2, 2, 5.)
        self.assertEqual((result["revision"], result["guid"]), (1, "44"))
        with self.assertRaisesRegex(ValueError, "no current vendor"):
            self.order("295", "2595", "revision=1")
        self.world.play.goto_object.assert_not_called()
        self.world.send_packet.assert_not_called()
        purchase.assert_called_once()

    @patch.object(merchant, "purchase")
    def test_never_send_for_a_stale_page_wrong_item_slot_vendor_or_distance(self, purchase):
        self.receive()
        self.receive()
        for args in [("295", "2595", "revision=1"), ("295", "2595", "revision=2", "slot=2"),
                     ("295", "1", "revision=2"), ("10", "2595", "revision=2"),
                     ("295", "2595", "revision=2", "revision=2"), ("295", "2595", "revision=0"),
                     ("295", "2595", "revison=2")]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.order(*args)
        self.npc.position.return_value = (5.1, 0, 0)
        with self.assertRaisesRegex(ValueError, "out of range"):
            self.order("295", "2595", "revision=2")
        self.assertNotIn(services.VENDOR_LIST, self.shop.replies)
        self.receive()
        self.world.play.objs.clear()
        with self.assertRaisesRegex(ValueError, "no longer visible"):
            self.order("295", "2595", "revision=3")
        self.world.send_packet.assert_not_called()
        purchase.assert_not_called()

    def test_search_filters_and_pages_the_same_inventory_by_original_slot(self):
        page = self.receive()
        first = page["offers"][0]
        page["offers"].extend((dict(first, slot=12, type=2), dict(first, slot=16, entry=159),
                               dict(first, slot=20), dict(first, slot=25, entry=117)))
        self.world.client_catalog.lookup.side_effect = lambda kind, key: {
            ("item", 2595): {"name": "Ale"}, ("currency", 2595): {"name": "Token"},
            ("item", 159): {"name": "Spring Water"}}.get((kind, key))

        def search(line):
            return self.shop.vendor_list(self.world, packed_guid, 1, line.split())

        item = search("item=2595 limit=1")
        self.assertEqual((item["total"], item["matched"], item["next_page"]), (5, 2, 2))
        self.assertEqual(item["offers"][0]["slot"], 5)
        self.world.client_catalog.lookup.assert_called_once_with("item", 2595)
        other = search("item=2595 limit=1 page=2")
        self.assertEqual(other["offers"][0]["slot"], 20)
        self.assertIsNone(other["next_page"])
        self.assertEqual(search("currency=2595")["offers"][0]["slot"], 12)
        water = search('name="ring WAT" limit=2')
        self.assertEqual((water["matched"], water["unnamed"], water["offers"][0]["slot"]), (1, 1, 16))
        self.assertEqual(search("item=117")["matched"], 1)
        self.assertEqual(search("name=missing")["offers"], [])
        self.assertEqual(search("page=2")["page_size"], 20)
        self.assertEqual(search("page=2")["offers"], [])
        self.assertEqual(search("")["revision"], 1)
        self.assertEqual(len(page["offers"]), 5)
        self.assertNotIn("name", first)
        self.world.play.goto_object.assert_not_called()
        self.world.send_packet.assert_not_called()

    def test_matching_entry_at_a_different_spawn_does_not_replace_or_spend_a_quote(self):
        page = self.receive()
        with self.assertRaisesRegex(ValueError, "different merchant"):
            self.shop.vendor_list(self.world, packed_guid, 1, ["guid=45"])
        with self.assertRaisesRegex(ValueError, "different merchant"):
            self.order("295", "2595", "revision=1", "guid=45")
        self.world.play.goto_object.assert_not_called()
        with self.assertRaisesRegex(ValueError, "selected merchant"):
            self.order("295", "2595", "guid=45")
        self.assertEqual(self.world.play.goto_object.call_args.kwargs["target_guid"], 45)
        self.assertIs(self.shop.replies[services.VENDOR_LIST], page)
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.shop.vendor_list(self.world, packed_guid, 1, ["guid=44"])["revision"], 1)

    def test_invalid_filters_do_not_approach_or_replace_the_page(self):
        page = self.receive()
        for query in ("limit=0", "page=-1", "name=", 'name=""', "item=1 currency=2",
                      "item=2 item=2", "currency=4294967296", "slot=1", "limit=2 1", "2"):
            with self.subTest(query=query), self.assertRaises(ValueError):
                self.shop.vendor_list(self.world, packed_guid, 1, ["295", *query.split()])
        self.assertIs(self.shop.replies[services.VENDOR_LIST], page)
        self.world.play.goto_object.assert_not_called()
        self.world.send_packet.assert_not_called()

    @patch.object(merchant, "purchase", return_value={"status": "unconfirmed"})
    def test_explicit_vendor_and_ordinary_buy_each_request_the_default_page(self, purchase):
        self.receive()
        self.world.send_packet.side_effect = lambda op, body: self.receive(159)
        page = self.shop.vendor_list(self.world, packed_guid, 1, ["295"])
        self.assertEqual((page["source"], page["revision"], page["offers"][0]["entry"]),
                         ("requested", 2, 159))
        result = self.order("295", "159")
        self.assertEqual(result["revision"], 3)
        self.assertEqual([c.args[0] for c in self.world.send_packet.call_args_list],
                         [services.VENDOR_LIST_REQUEST] * 2)
        self.assertNotIn(services.VENDOR_LIST, self.shop.replies)
        purchase.assert_called_once()
