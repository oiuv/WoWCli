import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, packed_guid
from wowcli.gameplay import trade


class TradeTests(unittest.TestCase):
    def test_trade_proposal_reports_the_partner_guid(self):
        self.assertEqual(trade.decode_status(ByteReader(bytes.fromhex("60 28 06 25"))),
                         (trade.PROPOSED, 0x0700000000000024))

    def test_offer_decodes_unwrapped_and_wrapped_items_and_the_non_transfer_slot(self):
        headers = BitWriter()
        headers.bits(2, 20)
        headers.bit(True)
        headers.bits(0, 17)
        headers.bit(False)
        headers.bits(0, 8)
        payload = (
            struct.pack("<IIIBQIII", 0, 0, 0, 1, 11, 7, 0, 7) + headers.flush()
            + struct.pack("<11IBII", 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 159, 2)
            + struct.pack("<BII", 6, 123, 1)
        )
        peer, offer = trade.decode_offer(ByteReader(payload))
        self.assertTrue(peer)
        self.assertEqual(offer["money_copper"], 11)
        self.assertEqual([(row["slot"], row["entry"], row["count"], row["wrapped"], row["transfers"])
                          for row in offer["items"]], [(0, 159, 2, False, True), (6, 123, 1, True, False)])

    def test_partner_offer_change_invalidates_an_earlier_acceptance(self):
        tracked = trade.TradeSession()
        world = SimpleNamespace(trade_session=tracked, client_catalog=SimpleNamespace(lookup=lambda *_: None),
                                emit=Mock(), pump=Mock(), send_packet=Mock())
        tracked.receive_status(world, trade.PROPOSED, 42)
        tracked.receive_status(world, trade.INITIATED, None)
        revision = tracked.revision
        tracked.accept_sent = True
        tracked.receive_offer(world, True, {"money_copper": 11, "spell_id": 0, "items": []})
        self.assertFalse(tracked.accept_sent)
        with self.assertRaisesRegex(ValueError, "offer changed"):
            trade.execute(world, packed_guid, "trade-accept", [str(revision)], 0)
        world.send_packet.assert_not_called()

    def test_completion_requires_the_copper_and_outgoing_item_changes(self):
        balance, carried = 100, [(255, 27, 81, 159, 2)]
        player = SimpleNamespace(
            me=lambda: SimpleNamespace(u64=lambda _: balance),
            inventory=lambda: carried,
            item_count=lambda entry: sum(row[4] for row in carried if row[3] == entry),
        )
        world = SimpleNamespace(play=player, emit=Mock())
        tracked = trade.TradeSession()
        tracked.receive_status(world, trade.PROPOSED, 42)
        tracked.receive_status(world, trade.INITIATED, None)
        tracked.own["items"] = [{"slot": 0, "entry": 159, "count": 2, "guid": "81", "transfers": True}]
        tracked.partner["money_copper"] = 11
        tracked.plan = tracked.capture_plan(player, 0)
        tracked.receive_status(world, trade.COMPLETE, None)
        balance += 11
        self.assertFalse(tracked.confirm_settlement(world, 0))
        carried.clear()
        self.assertTrue(tracked.confirm_settlement(world, 0))
        self.assertEqual(tracked.receipt, {"status": "verified", "copper_delta": 11,
                                          "items": [{"entry": 159, "quantity_delta": -2}]})
