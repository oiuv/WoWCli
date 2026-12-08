import struct
import unittest

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import auction_sales


class AuctionSalesTests(unittest.TestCase):
    def test_post_packet_serializes_one_stack_and_duration_in_minutes(self):
        expected = (struct.pack("<QQI", 1234567, 1234, 720)
                    + bytes.fromhex("87 ff f8 15 13 01 00 00 00 16 14 17 10 12 19 05 09 02 07 06 03 00 04"))
        actual = auction_sales.post_packet(
            BitWriter, 0x0807060504030201, 0x1817161514131211, 1, 1234, 1234567, 12
        )
        self.assertEqual(actual, expected)

    def test_command_result_identifies_player_action_and_lot(self):
        packet = bytes.fromhex("ff e0 05 00 09 03 04 06 07 02") + struct.pack("<IIII", 0, 1, 2048, 40)
        self.assertEqual(auction_sales.decode_result(ByteReader(packet)), {
            "player_guid": 0x0807060504030201, "error_code": 0, "action": 1, "auction_id": 2048,
        })
