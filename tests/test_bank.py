from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import (
    ByteReader, PlayState, UF_CONTAINER_NUM_SLOTS, UF_CONTAINER_SLOTS,
    UF_ITEM_STACK, UF_PLAYER_INV_SLOTS, packed_guid,
)
from wowcli.gameplay import bank


def world_object(entry, values):
    return SimpleNamespace(entry=entry, u32=lambda field: values.get(field, 0),
                           u64=lambda field: values.get(field, 0))


class BankTests(unittest.TestCase):
    def test_open_reply_guid(self):
        expected = 0xF13000997000A102
        body = packed_guid(expected, (2, 4, 3, 6, 5, 1, 7, 0), (7, 0, 5, 3, 6, 1, 4, 2))
        self.assertEqual(bank.decode_open(ByteReader(body)), expected)

    def test_bank_storage_includes_main_and_bag_slots(self):
        play = PlayState.__new__(PlayState)
        player = world_object(0, {
            UF_PLAYER_INV_SLOTS + 2 * 23: 11,
            UF_PLAYER_INV_SLOTS + 2 * 39: 12,
            UF_PLAYER_INV_SLOTS + 2 * 67: 30,
        })
        play.me = lambda: player
        play.objs = {
            11: world_object(159, {UF_ITEM_STACK: 4}),
            12: world_object(117, {UF_ITEM_STACK: 2}),
            13: world_object(774, {UF_ITEM_STACK: 1}),
            30: world_object(4238, {UF_CONTAINER_NUM_SLOTS: 6, UF_CONTAINER_SLOTS + 2: 13}),
        }
        self.assertEqual(play.inventory(), [(255, 23, 11, 159, 4)])
        self.assertEqual(play.bank_inventory(), [(255, 39, 12, 117, 2), (67, 1, 13, 774, 1)])

    def test_deposit_confirms_stack_merge_by_quantity(self):
        carried = [(255, 23, 11, 159, 4)]
        stored = [(255, 39, 12, 159, 2)]

        def wait(predicate, timeout):
            self.assertFalse(predicate())
            carried.clear()
            self.assertFalse(predicate())
            stored[0] = (255, 39, 12, 159, 6)
            return predicate()

        world = SimpleNamespace(
            play=SimpleNamespace(inventory=lambda: carried, bank_inventory=lambda: stored, _wait=wait),
            send_packet=Mock(), client_catalog=SimpleNamespace(lookup=lambda *_: None),
        )
        result = bank._move(world, "bank-deposit", 255, 23)
        world.send_packet.assert_called_once_with(0x066D, bytes((23, 255)))
        self.assertEqual((result["source_decrease"], result["destination_increase"], result["status"]),
                         (4, 4, "moved"))
