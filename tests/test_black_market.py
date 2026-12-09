import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import ByteReader, packed_guid
from wowcli.gameplay import black_market, mail


NPC = 0xF130004500230001


class BlackMarketTests(unittest.TestCase):
    def test_packets_use_the_black_market_formats(self):
        self.assertEqual(black_market.open_packet(packed_guid, NPC), bytes.fromhex("b9003144f022"))
        self.assertEqual(black_market.list_packet(packed_guid, NPC), bytes.fromhex("00000000e93122f04400"))
        prefix = struct.pack("<IIQ", 71665, 31, 310000)
        self.assertEqual(black_market.bid_packet(packed_guid, NPC, 31, 71665, 310000),
                         prefix + bytes.fromhex("ad4431f00022"))
        self.assertEqual(black_market.decode_hello(ByteReader(bytes.fromhex("e580312200f044"))), (NPC, True))

    def test_decode_multiple_market_rows_keeps_prices_and_high_bidder(self):
        layout = "<i4I3Q2I"
        body = (struct.pack("<I", 1000) + b"\x00\x00\x90"
                + struct.pack(layout, -42, 1, 31, 2, 71665, 100000, 0, 1, 62943, 55)
                + struct.pack(layout, 0, 2, 32, 2, 32458, 10500000000, 10000000000, 500000000, 62943, 70))
        page = black_market.decode_list(ByteReader(body))
        first, second = page["listings"]
        self.assertEqual(page["last_update"], 1000)
        self.assertEqual((first["random_property_id"], first["minimum_bid_copper"], first["high_bidder"]), (-42, 100000, False))
        self.assertEqual((second["auction_id"], second["current_bid_copper"], second["high_bidder"]), (32, 10000000000, True))

    def test_bid_matches_both_ids_and_waits_for_exact_debit(self):
        feature = black_market.BlackMarket()
        balance = [90000]
        world = SimpleNamespace(play=SimpleNamespace(money_copper=lambda: balance[0]), send_packet=Mock())
        npc = SimpleNamespace(guid=NPC)
        lot = {"auction_id": 31, "entry": 71665, "seconds_remaining": 70, "high_bidder": False,
               "minimum_bid_copper": 30000}
        page = {"status": "open", "listings": [lot]}
        self.assertEqual(feature.bid(world, packed_guid, npc, page, 31, 71666, 30000)["status"], "listing_changed")
        self.assertEqual(feature.bid(world, packed_guid, npc, page, 31, 71665, 29999)["status"], "bid_too_low")
        self.assertEqual(feature.bid(world, packed_guid, npc, page, 31, 71665, 90001)["status"], "insufficient_money")
        world.send_packet.assert_not_called()
        stages = iter((True, False))

        def wait(predicate, _):
            if next(stages):
                feature.bid_result = (32, 71665, 0)
                self.assertFalse(predicate())
                feature.bid_result = (31, 71666, 0)
                self.assertFalse(predicate())
                feature.bid_result = (31, 71665, 0)
            else:
                self.assertFalse(predicate())
                balance[0] -= 30000
            return predicate()

        world.play._wait = wait
        receipt = feature.bid(world, packed_guid, npc, page, 31, 71665, 30000)
        self.assertEqual((receipt["status"], receipt["spent_copper"], receipt["balance_copper"]),
                         ("bid_accepted", 30000, 60000))
        world.send_packet.assert_called_once()

    def test_notices_and_mail_distinguish_outbid_and_won(self):
        outbid = black_market.decode_notice(black_market.OUTBID, ByteReader(struct.pack("<III", 71665, 1, 1)))
        won = black_market.decode_notice(black_market.WON, ByteReader(struct.pack("<III", 1, 71665, 1)))
        self.assertEqual(outbid, ("black_market_outbid", 71665))
        self.assertEqual(won, ("black_market_won", 71665))
        self.assertEqual(mail.decode_black_market_subject("71665:0:0:31:1"),
                         {"auction_id": 31, "entry": 71665, "count": 1, "status": "outbid"})
        self.assertEqual(mail.decode_black_market_subject("71665:0:1:31:1")["status"], "won")
        self.assertIsNone(mail.decode_black_market_subject("71665:0:9:31:1"))
