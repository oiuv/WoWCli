import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import loot, loot_packets as packets


class LootTests(unittest.TestCase):
    def test_view_preserves_availability_slot_and_currency_separately(self):
        bits = BitWriter()
        bits.bits(0b10, 2)
        bits.bit(0)
        bits.bits(1, 20)
        bits.bits(0, 6)
        bits.bits(0b0110, 4)  # copper present, personal loot, reserved, single source
        bits.bits(0, 2)
        bits.bits(1, 19)
        bits.bit(1)  # loot GUID byte 0
        bits.bits(7, 3)  # need/greed roll in progress
        bits.bits(0b01000, 5)
        bits.bits(0b01, 2)  # source GUID byte 0
        bits.bits(4, 3)
        bits.bits(0b00010, 5)
        payload = (
            bits.flush() + struct.pack("<5IiBI", 3, 2, 159, 4, 0, -2, 5, 18084)
            + struct.pack("<IBIBI", 9, 1, 100, 6, 396) + bytes((0x22, 0x44))
        )
        view = packets.decode_response(ByteReader, payload)
        self.assertEqual((view["source_guid"], view["loot_guid"], view["money_copper"]), (0x23, 0x45, 9))
        item, = view["items"]
        self.assertEqual((item["slot"], item["entry"], item["count"], item["available"]), (5, 159, 2, False))
        self.assertEqual(view["currencies"], [{"slot": 6, "currency_id": 396, "count": 100, "slot_type": 4}])

    def test_item_is_confirmed_after_both_slot_removal_and_bag_update(self):
        window = {"loot_guid": 44, "source_guid": 30, "removed": set()}
        item = {"slot": 2, "entry": 159, "count": 2}
        carried = [(255, 23, 58, 159, 5)]

        def wait(predicate, _timeout):
            self.assertFalse(predicate())
            window["removed"].add(2)
            self.assertFalse(predicate())
            carried[0] = (255, 23, 58, 159, 7)
            return predicate()

        world = SimpleNamespace(play=SimpleNamespace(inventory=lambda: carried, _wait=wait),
                                inventory_failure=None, send_packet=Mock())
        result, = loot._take(world, BitWriter, [(window, item)])
        world.send_packet.assert_called_once_with(packets.STORE, bytes.fromhex("00 00 02 40 2d 02"))
        self.assertEqual((result["status"], result["count"]), ("taken", 2))

    def test_money_waits_for_the_actual_shared_award_instead_of_the_shown_total(self):
        state = loot.LootSession()
        state.windows[44] = {"money_copper": 9}
        balance = 30
        me = SimpleNamespace(u64=lambda _: balance)

        def wait(predicate, _timeout):
            nonlocal balance
            self.assertFalse(predicate())
            state.windows[44]["money_copper"] = 0
            state.payouts.append({"received_copper": 4, "shared": True})
            self.assertFalse(predicate())
            balance += 4
            return predicate()

        world = SimpleNamespace(loot_state=state, play=SimpleNamespace(me=lambda: me, _wait=wait), send_packet=Mock())
        result = loot._money(world, 1)
        world.send_packet.assert_called_once_with(packets.MONEY)
        self.assertEqual((result["status"], result["offered_copper"], result["received_copper"]), ("taken", 9, 4))
