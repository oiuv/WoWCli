import struct
import unittest

from wowcli.cli import BitWriter, ByteReader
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
