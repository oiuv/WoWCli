import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import auction_notices as notices
from wowcli.packet import ByteReader


BIDDER = 0x0700000000000003
BID = bytes.fromhex("28 06 9f000000 07000000 02 00000000 00000000 2a000000")
FULL = bytes.fromhex("ff 09 05 9f000000 03 02 07000000 00 00000000 07 04 06 00000000 2a000000")


def owner(auction_id=42, bid=123):
    return struct.pack("<IIIIfQB", 0, auction_id, 159, 0, 3600, bid, 0x80)


class AuctionNoticeTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid = BIDDER
        w.emit, w.send_packet = Mock(), Mock()
        w.npc_services.latest_auction_search = (7, [{"auction_id": 42}, {"auction_id": 43}])

    def query(self, args=""):
        cli.run_verb(self.w, None, "auction-notices " + args, strict=True)
        self.assertEqual(self.w.emit.call_args.args, ("auction_notices",))
        return json.loads(self.w.emit.call_args.kwargs["data"])["notices"]

    def test_winning_and_outbid_notifications_do_not_invent_a_price(self):
        self.assertEqual(self.query(), [])
        self.w.auto(notices.BIDDER, FULL)
        self.assertEqual(self.w.emit.call_args.args, ("auction_notice",))
        self.assertEqual(self.w.npc_services.latest_auction_search, (7, [{"auction_id": 43}]))
        self.w.auto(notices.BIDDER, BID)
        old, new = self.query("42")
        self.assertEqual((old["status"], old["bidder_guid"]), ("outbid", str(0x0807060504030201)))
        self.assertEqual(new, {"status": "won", "bidder_guid": str(BIDDER), "house_id": 7,
                              "entry": 159, "auction_id": 42, "bid_copper": None})
        self.assertEqual(self.query("42 limit=1"), [new])
        self.w.send_packet.assert_not_called()

    def test_owner_gross_bid_and_unsold_expiry_share_a_flag(self):
        self.w.auto(notices.OWNER, owner(bid=1 << 34))
        self.w.auto(notices.OWNER, owner(43, 0))
        sold, expired = self.query()
        self.assertEqual((sold["bid_copper"], sold["status"]), (1 << 34, "sold"))
        self.assertEqual(expired["status"], "expired")
        self.assertTrue(expired["reported_sold"])
        self.assertEqual(expired["reported_delay_seconds"], 3600)
        self.assertEqual(self.query("42 limit=1"), [sold])
        self.assertEqual(self.query("limit=0"), [])
        self.assertEqual(self.w.npc_services.latest_auction_search, (7, []))

    def test_invalid_payloads_leave_the_current_search_intact(self):
        for op, body in ((notices.OWNER, owner(0)), (notices.BIDDER, BID[:-1]),
                         (notices.OWNER, owner()[:-1]), (notices.BIDDER, FULL + b"!")):
            with self.assertRaises((IndexError, ValueError, struct.error)):
                self.w.auction_notices.receive(self.w, op, ByteReader(body))
        self.assertEqual(len(self.w.npc_services.latest_auction_search[1]), 2)
        for args in ("0", "x", "42 limit=51", "42 43", "limit=-1"):
            with self.assertRaises(ValueError):
                self.query(args)
        self.assertEqual(self.query(), [])
        self.w.send_packet.assert_not_called()
