import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, packed_guid
from wowcli.gameplay import mail


class MailTests(unittest.TestCase):
    def test_empty_mailbox(self):
        result = mail.decode_list(ByteReader(bytes(7)))
        self.assertEqual(result, {"total": 0, "returned": 0, "messages": []})

    def test_auction_return_keeps_attachment_id_distinct_from_entry(self):
        header = BitWriter()
        header.bits(1, 18)
        header.bit(1)  # numeric sender, auction house
        header.bits(6, 8)
        header.bits(3, 13)
        header.bits(0, 2)
        header.bits(1, 17)
        header.bit(1)
        header.bits(0, 8)
        header.bit(0)  # item has no unlocked flag
        attachment = (
            struct.pack("<IIIIII", 60001, 8, 4, 1234, 2, 3)
            + bytes(8 * 12)
            + struct.pack("<iiIIBI", -9, -1, 10, 5, 0, 159)
        )
        message = (
            attachment + b"321" + struct.pack("<IIQ", 199, 0, 0) + b"159::5"
            + struct.pack("<IfQIIBI", 62, 29.5, 0, 8, 7, 2, 0)
        )
        packet = struct.pack("<I", 1) + header.flush() + message
        result = mail.decode_list(ByteReader(packet))
        record, = result["messages"]
        item, = record["attachments"]
        self.assertEqual((record["mail_id"], record["type"], record["sender_id"], record["subject"]),
                         (199, 2, 7, "159::5"))
        self.assertEqual((item["attachment_id"], item["entry"], item["count"], item["unlocked"]),
                         (60001, 159, 5, False))
        response = mail.decode_result(ByteReader(struct.pack("<6I", 199, 0, 0, 2, 60001, 5)))
        self.assertEqual((response["mail_id"], response["attachment_id"], response["count"]), (199, 60001, 5))

    def test_take_money_waits_for_receipt_and_balance_change(self):
        balance = [100]
        player = SimpleNamespace(u64=lambda _: balance[0])
        services = SimpleNamespace(replies={})
        steps = []

        def wait(predicate, timeout):
            self.assertFalse(predicate())
            if not steps:
                steps.append("receipt")
                services.replies[mail.RESULT] = {
                    "mail_id": 12, "action": mail.MONEY_TAKEN, "attachment_id": 0, "error_code": 0,
                }
            else:
                steps.append("balance")
                balance[0] = 400
            return predicate()

        world = SimpleNamespace(play=SimpleNamespace(me=lambda: player, _wait=wait),
                                npc_services=services, send_packet=Mock())
        outcome = mail._take_money(world, packed_guid, SimpleNamespace(guid=0x0807060504030201),
                                   {"mail_id": 12, "money_copper": 300}, 1)
        expected = struct.pack("<IQ", 12, 300) + bytes.fromhex("ff 09 03 04 00 05 02 06 07")
        world.send_packet.assert_called_once_with(0x06FA, expected)
        self.assertEqual(outcome, {"mail_id": 12, "money_copper": 300, "status": "taken"})
        self.assertEqual(steps, ["receipt", "balance"])

    def test_cod_collection_waits_for_item_and_payment(self):
        balance, count = 4, 0
        me = SimpleNamespace(u64=lambda _: balance)
        replies = {}
        steps = []

        def wait(predicate, _timeout):
            nonlocal balance, count
            self.assertFalse(predicate())
            if not steps:
                steps.append("ack")
                replies[mail.RESULT] = {"mail_id": 12, "action": mail.ITEM_TAKEN,
                                         "attachment_id": 30, "error_code": 0, "count": 1}
            else:
                steps.append("inventory and wallet")
                count += 1
                self.assertFalse(predicate())
                balance -= 3
            return predicate()

        world = SimpleNamespace(play=SimpleNamespace(me=lambda: me, item_count=lambda _: count, _wait=wait),
                                npc_services=SimpleNamespace(replies=replies), send_packet=Mock())
        item = {"attachment_id": 30, "entry": 159, "count": 1}
        result = mail._take(world, packed_guid, SimpleNamespace(guid=27), {"mail_id": 12, "cod_copper": 3}, item, 1)
        self.assertEqual((result["status"], result["spent_copper"]), ("taken", 3))
        self.assertEqual(steps, ["ack", "inventory and wallet"])
