import struct
import unittest

from wowcli.cli import BitWriter, ByteReader, packed_guid
from wowcli.gameplay import guild_bank_packets as wire


class GuildBankPacketTests(unittest.TestCase):
    def test_personal_and_bank_transfer_positions(self):
        deposit = wire.swap_packet(BitWriter, packed_guid, 0, (1, 8, 0), 3, bag=(255, 24))
        self.assertEqual(deposit, struct.pack("<IBBIB", 3, 8, 0, 0, 1) + bytes.fromhex("4301ff18"))

        withdraw = wire.swap_packet(BitWriter, packed_guid, 0, (1, 8, 2449), 2, withdraw=True)
        self.assertEqual(withdraw, struct.pack("<IBBIB", 2, 8, 1, 2449, 1) + bytes.fromhex("5b05"))

        move = wire.swap_packet(BitWriter, packed_guid, 0, (1, 8, 0), 2, source=(0, 3, 2449))
        self.assertEqual(move, struct.pack("<IBBIB", 2, 8, 0, 0, 1) + bytes.fromhex("1045")
                         + struct.pack("<IBB", 2449, 3, 0))

    def test_list_preserves_item_modifiers_and_cleared_slot(self):
        name, icon = "补给".encode("utf-8"), b"INV_Misc_Bag_07"
        bits = BitWriter()
        bits.bit(True)
        bits.bits(1, 21)
        bits.bits(2, 18)
        bits.bits(len(icon), 9)
        bits.bits(len(name), 7)
        bits.bit(True)
        bits.bits(1, 21)
        bits.bit(False)
        bits.bits(0, 21)

        item = (struct.pack("<13IiI", 8, 0, 1, 300, 501, 12, 5, 42, 43,
                            2449, 0, 3, 2, -4, 900))
        cleared = struct.pack("<10I", 0, 0, 0, 0, 0, 0, 0, 5, 0, 0)
        label = struct.pack("<I", 0) + icon + name
        result = wire.decode_list(ByteReader(struct.pack("<IQi", 0, 10000, -1)
                                             + bits.flush() + item + cleared + label))

        self.assertTrue(result["full"])
        self.assertEqual(result["money_copper"], 10000)
        self.assertEqual(result["remaining_slots"], -1)
        self.assertEqual(result["tabs"], [{"tab": 1, "name": "补给", "icon": icon.decode()}])
        self.assertEqual(result["items"][2], {
            "entry": 2449, "count": 3, "locked": True, "flags": 8, "charges": 0,
            "socket_enchants": [{"index": 1, "id": 300}], "enchantment": 501,
            "modifiers": {0: 42, 2: 43}, "random_property": -4, "suffix_factor": 900,
        })
        self.assertIsNone(result["items"][5])

    def test_log_reports_currency_and_actor(self):
        bits = BitWriter()
        bits.bit(True)
        bits.bits(1, 21)
        for bit in (1, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0):
            bits.bit(bit)
        entry = struct.pack("<IBBQQ", 15, 4, 18, 123456, 25)
        result = wire.decode_log(ByteReader(struct.pack("<I", wire.TABS) + bits.flush() + entry))
        self.assertEqual(result["tab"], wire.TABS)
        self.assertEqual(result["cash_flow_copper"], 25)
        self.assertEqual(result["events"], [{
            "actor_guid": "19", "event": "deposit_money", "event_code": 4, "age_seconds": 15,
            "item_id": None, "count": None, "money_copper": 123456, "destination_tab": None,
        }])


if __name__ == "__main__":
    unittest.main()
