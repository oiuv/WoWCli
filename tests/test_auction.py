import struct
import unittest

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import auction


def _listing(auction_id, entry, enchantment, modifier_mask, modifier_values):
    enchantments = struct.pack("<III", enchantment, 10 if enchantment else 0, 1 if enchantment else 0)
    enchantments += bytes(7 * 12)
    return (
        struct.pack("<II", auction_id, entry) + enchantments
        + struct.pack("<I", modifier_mask)
        + b"".join(struct.pack("<I", value) for value in modifier_values)
        + struct.pack("<iIIiI", -27, 33, 7, -1, 0)
        + struct.pack("<QQQQIQQ", 1007, 0x100000001, 300, 0x200000002, 123456, 0, 0)
    )


class AuctionTests(unittest.TestCase):
    def test_reads_the_open_auction_house_and_packed_guid(self):
        body = bytes.fromhex("ff 80 05 07 00 00 00 04 02 09 03 00 06 07")
        self.assertEqual(auction.decode_hello(ByteReader(body)), {
            "guid": 0x0807060504030201, "house_id": 7, "enabled": True,
        })

    def test_writes_paged_search_filters_and_utf8_length(self):
        query = bytes.fromhex("e9939c e79fbf").decode("utf-8")
        search = auction.search_parameters(query, {
            "offset": "50", "item-class": "2", "item-subclass": "5",
            "inventory-type": "17", "quality": "3", "min-level": "10",
            "max-level": "30", "usable": "1",
        })
        expected = (
            struct.pack("<IIIBBBIII", 17, 50, 2, 0, 30, 10, 3, 5, 0)
            + bytes.fromhex("f7 06 c0 06 05 04 00 09 02 e9939c e79fbf 03 07")
        )
        self.assertEqual(auction.search_packet(BitWriter, 0x0807060504030201, search), expected)

    def test_reads_multiple_listings_with_variable_item_fields(self):
        body = (
            struct.pack("<I", 2)
            + _listing(4321, 2770, 2159, 0b100100, (581, 22))
            + _listing(4322, 2835, 0, 0, ())
            + struct.pack("<II", 52, 300)
        )
        page = auction.decode_search(ByteReader(body))
        self.assertEqual((page["returned"], page["total"], page["search_delay_ms"]), (2, 52, 300))
        first, second = page["listings"]
        self.assertEqual(first["start_bid_copper"], 0x100000001)
        self.assertEqual(first["buyout_copper"], 0x200000002)
        self.assertEqual(first["seller_guid"], "1007")
        self.assertEqual(first["random_property_id"], -27)
        self.assertEqual(first["enchantments"], [{"slot": 0, "id": 2159, "duration": 10, "charges": 1}])
        self.assertEqual(first["modifiers"], [{"index": 2, "value": 581}, {"index": 5, "value": 22}])
        self.assertEqual((second["auction_id"], second["entry"]), (4322, 2835))
        self.assertEqual(second["modifiers"], [])
        with self.assertRaises(ValueError):
            auction.decode_search(ByteReader(body + b"x"))
