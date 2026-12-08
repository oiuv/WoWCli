import struct
import unittest

from wowcli.cli import BitWriter, packed_guid
from wowcli.gameplay import auction_buyer


class AuctionBuyerTests(unittest.TestCase):
    def test_bid_and_bidder_list_packets(self):
        guid = 0x0807060504030201
        self.assertEqual(auction_buyer.bid_packet(packed_guid, guid, 17, 5000),
                         struct.pack("<IQ", 17, 5000) + bytes.fromhex("ff 05 02 03 04 06 07 09 00"))
        self.assertEqual(auction_buyer.bids_packet(BitWriter, guid),
                         bytes(4) + bytes.fromhex("fc 06 05 04 03 00 02 07 09 06"))

    def test_bid_amount_keeps_purchase_and_standard_bid_distinct(self):
        listing = {"start_bid_copper": 200, "current_bid_copper": 300,
                   "outbid_increment_copper": 15, "buyout_copper": 5000}
        auction_buyer._validate_amount("auction-bid", listing, 315)
        auction_buyer._validate_amount("auction-buyout", listing, 5000)
        with self.assertRaisesRegex(ValueError, "minimum bid of 315"):
            auction_buyer._validate_amount("auction-bid", listing, 314)
        with self.assertRaisesRegex(ValueError, "use auction-buyout"):
            auction_buyer._validate_amount("auction-bid", listing, 5000)
        with self.assertRaisesRegex(ValueError, "exact buyout"):
            auction_buyer._validate_amount("auction-buyout", listing, 4999)
