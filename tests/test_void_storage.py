from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, packed_guid
from wowcli.gameplay import item_templates, void_storage
from wowcli.gameplay import void_storage_packets as packets


NPC = 0xF130004500230001
ITEM = 0x400000B2000000A1
STORED = 0xABC


class VoidStorageTests(unittest.TestCase):
    def test_transfer_preserves_both_guid_lists_and_npc(self):
        self.assertEqual(packets.encode_transfer(BitWriter, NPC, [ITEM], [STORED]),
                         bytes.fromhex("c00000624000005132 b341a0 bd0b f044220031"))

    def test_swap_request_and_empty_destination_reply(self):
        self.assertEqual(packets.encode_swap(BitWriter, NPC, STORED, 7),
                         bytes.fromhex("07000000 87c1 4400f0220b31bd"))
        reply = ByteReader(bytes.fromhex("284020 bd0b 07000000"))
        self.assertEqual(packets.decode_swap_result(reply), (STORED, 7, 0, None))

    def test_unlock_checks_funds_and_waits_for_both_flag_and_debit(self):
        balances = [void_storage.UNLOCK_COST - 1, 0]
        player = SimpleNamespace(u32=lambda _: balances[1])
        play = SimpleNamespace(me=lambda: player, money_copper=lambda: balances[0])
        world = SimpleNamespace(play=play, send_packet=Mock())
        storage = void_storage.VoidStorage()
        npc = SimpleNamespace(guid=NPC)
        denied = storage.unlock(world, packed_guid, npc, 0)
        self.assertEqual(denied["status"], "insufficient_money")
        world.send_packet.assert_not_called()
        balances[0] = void_storage.UNLOCK_COST

        def wait(predicate, timeout):
            balances[1] = void_storage.UNLOCKED_FLAG
            self.assertFalse(predicate())
            balances[0] = 0
            self.assertTrue(predicate())

        play._wait = wait
        result = storage.unlock(world, packed_guid, npc, 0)
        self.assertEqual((result["status"], result["balance_copper"]), ("unlocked", 0))
        world.send_packet.assert_called_once()

    def test_deposit_requires_confirmation_for_loss_and_rejects_ineligible_items(self):
        entry = 85990
        carried = [(255, 23, ITEM, entry, 1)]
        item = SimpleNamespace(typeid=1, item_modifier=lambda _: 0,
                               u32=lambda field: {5: void_storage.SOULBOUND, 106: 4643}.get(field, 0))
        play = SimpleNamespace(inventory=lambda: carried, objs={ITEM: item})
        templates = SimpleNamespace(fetch=Mock(), records={
            entry: item_templates.ItemTemplate("Robe", (2, 4, 0), 4848, 0, stack_size=1),
        })
        world = SimpleNamespace(play=play, item_templates=templates)
        storage = void_storage.VoidStorage()
        args = world, BitWriter, [str(ITEM)], 100, 5, 7
        with self.assertRaisesRegex(ValueError, "use confirm=1"):
            storage.deposit_items(*args, False)
        deposit, = storage.deposit_items(*args, True)
        self.assertEqual(deposit["removed_modifications"], ["enchants_or_gems"])
        item.u32 = lambda _: 0
        with self.assertRaisesRegex(ValueError, "must be soulbound"):
            storage.deposit_items(*args, True)
