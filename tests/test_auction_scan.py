import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import auction, auction_scan, services


def page(ids, scan=32, end=89):
    header = struct.pack("<5I", 0, scan, 1500, end, ids[-1] if ids else 0)
    bits = BitWriter()
    bits.bits(len(ids), 17)
    data = bytearray()
    for identifier in ids:
        bits.bits(0xFFFFF, 20)
        bits.bits(1, 20)
        bits.bits(0xF, 4)
        data += bytes(4) + bytes.fromhex("17 13 23 04 00 27")
        data += struct.pack("<IIIiBi", 55, 45000, 6000, -3, 2, 321) + bytes.fromhex("07 14 06")
        data += struct.pack("<iQI", -7, 0x100000002, identifier) + bytes.fromhex("02 22 20 19 12")
        data += bytes(4) + bytes.fromhex("09 10") + struct.pack("<IQ", 6, 500)
        data += bytes.fromhex("15 24 16") + struct.pack("<I", 1234) + bytes.fromhex("29 26")
        data += struct.pack("<Q", 25) + b"\x03" + struct.pack("<Q", 300) + bytes.fromhex("25 05")
        data += struct.pack("<iII", -1, 159, 0)
    return header + bits.flush() + data


class AuctionScanTests(unittest.TestCase):
    def test_multiple_guid_headers_and_variable_enchantments(self):
        result = auction_scan.decode_page(ByteReader(page([14, 17])))
        self.assertEqual((result["last_id"], result["end_id"], result["returned"]), (17, 89, 2))
        first = result["listings"][0]
        self.assertEqual((first["auction_id"], first["entry"], first["count"]), (14, 159, 6))
        self.assertEqual(first["item_guid"], str(0x2827262524232221))
        self.assertEqual(first["seller_guid"], str(0x0807060504030201))
        self.assertEqual(first["bidder_guid"], str(0x1817161514131211))
        self.assertEqual(first["buyout_copper"], 0x100000002)
        self.assertEqual(first["enchantments"], [{"id": 321, "charges": -3, "slot": 2, "duration": 6000}])
        self.assertEqual(result["listings"][1]["random_property_id"], -7)

    def test_rejects_bad_counts_trailing_bytes_and_inconsistent_last_id(self):
        for packet in (bytes(20) + b"\x00\x01", page([17]) + b"x",
                       page([11])[:16] + page([17])[16:20] + page([11])[20:],
                       bytes(20) + b"\xff\xff\xff"):
            with self.assertRaises(ValueError):
                auction_scan.decode_page(ByteReader(packet))

    def setUp(self):
        self.services = services.NpcServices()
        self.services.client_record = Mock(return_value={"name": "Water"})
        self.world = SimpleNamespace(emit=Mock(), npc_services=self.services, pump=Mock(),
                                     play=SimpleNamespace(_wait=lambda done, _: done()), send_packet=Mock())
        self.npc = SimpleNamespace(guid=0x0807060504030201)

    def scan(self, line, body):
        self.world.send_packet.side_effect = lambda *_: self.services.receive(0x1AAB, ByteReader(body))
        with patch.object(auction, "open_house", return_value=(self.npc, {"house_id": 7})):
            run_verb(self.world, None, line, strict=True)
        event = self.world.emit.call_args
        self.assertEqual(event.args[0], "auction_scan")
        return json.loads(event.kwargs["data"])

    def test_continuation_respects_delay_and_cannot_authorize_a_bid(self):
        self.services.latest_auction_search = (7, [{"auction_id": 9}])
        with patch("time.monotonic", return_value=100.0):
            first = self.scan("auction-scan 8670 limit=2", page([14, 17]))
            self.assertEqual(first["status"], "more")
            self.assertEqual(first["next_command"], "auction-scan 8670 limit=2 cursor=32:17:89")
            self.assertEqual(first["listings"][0]["name"], "Water")
            self.assertIsNone(self.services.latest_auction_search)
            second = self.scan(first["next_command"], page([89], end=0))
        self.world.pump.assert_called_once_with(1.5)
        self.world.send_packet.assert_called_with(0x0743, struct.pack("<4I", 2, 17, 32, 89)
                                                  + bytes.fromhex("ff 09 00 06 04 03 07 05 02"))
        self.assertEqual(second["status"], "complete")
        self.assertIsNone(second["next_cursor"])
        self.assertIsNone(second["next_command"])

    def test_empty_or_throttled_is_distinct_from_complete_and_old_cursor(self):
        empty = bytes.fromhex("00" * 8 + "dc050000" + "00" * 10)
        for body in (empty, empty + bytes(1)):
            reply = self.scan("auction-scan 8670", body)
            self.assertEqual(reply["status"], "unavailable")
            self.assertEqual(reply["search_command"], "auction-search 8670")
        for response in (page([5]), page([35], scan=33)):
            self.assertEqual(self.scan("auction-scan 8670 cursor=32:17:89", response)["status"], "unconfirmed")
        self.assertEqual(self.scan("auction-scan 8670", page([89]))["status"], "complete")

    def test_rejects_invalid_parameters_before_approaching(self):
        for arg in ("limit=0", "limit=101", "cursor=0:1:2", "cursor=1:8:7", "cursor=3:4",
                    "cursor=32:1:4294967296", "offset=50"):
            with self.assertRaises(ValueError):
                run_verb(self.world, None, "auction-scan 8670 " + arg, strict=True)
        self.world.send_packet.assert_not_called()
