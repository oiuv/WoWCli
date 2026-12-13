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

    def test_transfer_changes_with_creator_and_both_directions(self):
        raw = bytes.fromhex("1ff1ffff 07000000 27 5c040000 2625 34120000 2207 fcffffff "
                            "05292423000406 03000000 03022009 1915131714101612")
        changes = packets.decode_transfer_changes(ByteReader(raw))
        self.assertEqual(changes, {
            "deposited": [{"guid": str(0x0807060504030201), "slot": 7, "entry": 1116,
                           "creator_guid": str(0x2827262524232221), "suffix_factor": 0x1234,
                           "random_property_id": -4, "upgrade_id": 3}],
            "withdrawn_guids": [str(0x1817161514131211)],
        })
        self.assertEqual(packets.decode_transfer_changes(ByteReader(b"\0")), {"deposited": [], "withdrawn_guids": []})
        for bad in (b"\xa0", b"\x0a", raw + b"\0"):
            with self.assertRaises(ValueError):
                packets.decode_transfer_changes(ByteReader(bad))

    def test_transfer_links_follow_receipt_order_for_duplicate_entries(self):
        sources = [{"entry": 1116, "guid": key} for key in ("55", "33")]
        stored = [{"entry": 1116, "guid": key} for key in ("4", "5")]
        changes = {"deposited": stored[::-1], "withdrawn_guids": []}
        self.assertTrue(void_storage.changes_match(changes, stored, []))
        self.assertFalse(void_storage.changes_match(changes, stored[:1], []))
        self.assertIsNone(void_storage.changes_match(None, stored, []))
        added = [dict(row) for row in stored]
        void_storage.link_items(changes, sources, added, [], [], [])
        self.assertEqual([row["source_guid"] for row in added], ["33", "55"])
        changes = {"deposited": [], "withdrawn_guids": ["5", "4"]}
        self.assertTrue(void_storage.changes_match(changes, [], stored))
        self.assertFalse(void_storage.changes_match(changes, [], [stored[0], dict(stored[1], guid="7")]))
        receipts = [{"entry": 1116, "bag": 255, "slot": slot, "count": 1} for slot in (25, 23)]
        items = [(255, 23, 90, 1116, 1), (255, 25, 95, 1116, 1)]
        for incomplete in (receipts[:1], receipts[:1] * 2, [receipts[0], dict(receipts[1], entry=1182)]):
            void_storage.link_items(changes, [], [], stored, incomplete, items)
            self.assertFalse(any("returned_item" in row for row in stored))
        void_storage.link_items(changes, [], [], stored, receipts, items)
        self.assertEqual(stored[0]["returned_item"], {"guid": "90", "bag": 255, "slot": 23})
        self.assertEqual(stored[1]["returned_item"], {"guid": "95", "bag": 255, "slot": 25})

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
