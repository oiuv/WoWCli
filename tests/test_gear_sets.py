import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, packed_guid
from wowcli.gameplay import gear_set_packets as packets, gear_sets


ITEM = 0x4000000000001234
LIST = bytes.fromhex(
    "00 00 42 50 40 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 06 03 "
    "10 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 02 08 41 "
    "13 35 00 02 00 00 00 e9 9b a8 36 28 58 04 00 00 00 54 65 73 74 05")
ASSIGNED = bytes.fromhex("44 02 00 00 00 28 36")


class EquipmentPacketTests(unittest.TestCase):
    def test_load_two_interleaved_headers_then_utf8_names_and_sparse_items(self):
        first, second = packets.decode_sets(ByteReader(LIST)).values()
        self.assertEqual(first, packets.GearSet(2, 0x2937, "雨", "X", (ITEM, 1) + (0,) * 17))
        self.assertEqual(second, packets.GearSet(4, 4, "Test", "", (0,) * 19))
        self.assertEqual(packets.decode_id(ByteReader(ASSIGNED)), (2, 0x2937))
        self.assertEqual(packets.decode_sets(ByteReader(bytes(3))), {})
        for invalid in (bytes.fromhex("00 01 60"), LIST + bytes(1)):
            with self.assertRaises(ValueError):
                packets.decode_sets(ByteReader(invalid))

    def test_save_mask_ignore_sentinel_and_delete_use_their_own_byte_orders(self):
        gear = packets.GearSet(2, 0x2937, "雨", "X", (ITEM, 1) + (0,) * 17)
        expected = (bytes.fromhex("02 00 00 00 62 40") + bytes(17)
                    + bytes.fromhex("44 0c 01 00 36 13 35 41 00 58 e9 9b a8 28"))
        self.assertEqual(packets.encode_save(BitWriter, gear), expected)
        self.assertEqual(packets.encode_delete(packed_guid, gear.guid), bytes.fromhex("14 36 28"))


class EquipmentSetTests(unittest.TestCase):
    def setUp(self):
        self.sets = gear_sets.EquipmentSets()
        self.worn = {0: ITEM, 1: ITEM + 1, 19: ITEM + 2}
        player = SimpleNamespace(u64=lambda field: self.worn.get(field // 2, 0))
        self.world = SimpleNamespace(
            play=SimpleNamespace(me=lambda: player, objs={}, _wait=lambda done, timeout: done()),
            client_catalog=SimpleNamespace(lookup=lambda *_: None), emit=Mock(), send_packet=Mock(),
        )

    def command(self, line):
        self.sets.execute(self.world, BitWriter, packed_guid, 0, line.split()[0], line, skills_field=100)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def load(self):
        self.sets.receive(packets.LOAD, ByteReader(LIST))

    def test_save_requires_the_list_and_an_assigned_id_at_the_correct_index(self):
        with self.assertRaisesRegex(ValueError, "wait"):
            self.command("gear-set-save Test")
        self.sets.receive(packets.LOAD, ByteReader(bytes(3)))

        def send(op, body):
            self.assertEqual(op, packets.SAVE)
            self.assertEqual(body[:4], bytes(4))
            self.sets.receive(packets.ASSIGNED_ID, ByteReader(ASSIGNED))

        self.world.send_packet.side_effect = send
        result = self.command('gear-set-save "Healer set" ignore=neck')
        self.assertEqual((result["status"], result["guid"]), ("unconfirmed", None))
        self.assertEqual(self.command('gear-set-save "Healer set"')["status"], "pending")
        self.sets.receive(packets.ASSIGNED_ID, ByteReader(bytes.fromhex("04 00 00 00 00 03")))
        self.assertEqual(self.command("gear-sets 0")["sets"][0]["guid"], "2")
        self.world.send_packet.assert_called_once()

    def test_listing_distinguishes_empty_and_ignored_slots(self):
        self.load()
        first, second = self.command("gear-sets")["sets"]
        self.assertEqual((first["matches"], first["ignored_slots"]), (True, ["neck"]))
        self.assertEqual(second["different_slots"], ["head", "neck"])
        rows = self.command("gear-sets 雨")["sets"][0]["slots"]
        self.assertEqual(len(rows), 19)
        self.assertEqual([row["action"] for row in rows[:3]], ["equip", "ignore", "clear"])

    def test_creation_and_explicit_replacement_preserve_ignore_mask(self):
        self.load()
        for invalid in ("gear-set-save Foo ignore=bag1", "gear-set-save 5", "gear-set-save Foo replace=1",
                        "gear-set-save Foo ignore=head ignore=legs", "gear-set-save " + "x" * 32):
            with self.assertRaises(ValueError):
                self.command(invalid)
        self.assertEqual(self.command("gear-set-save 雨")["status"], "already_exists")
        self.assertEqual(self.command("gear-set-save 2 replace=1")["status"], "unchanged")
        self.world.send_packet.assert_not_called()
        self.worn.pop(0)
        result = self.command("gear-set-save 2 replace=1")
        self.assertEqual((result["status"], result["ignored_slots"]), ("update_sent", ["neck"]))
        self.assertEqual(self.sets.sets[2].items[:2], (0, 1))
        self.assertEqual(self.command("gear-set-save 2 ignore=none replace=1")["ignored_slots"], [])
        self.load()
        self.assertIsNone(self.command("gear-sets 2")["sets"][0]["pending"])

    def test_delete_needs_confirmation_and_reserves_the_index_until_relogin(self):
        self.load()
        self.assertEqual(self.command("gear-set-delete 雨")["status"], "confirmation_required")
        result = self.command("gear-set-delete 2 confirm=1")
        self.assertEqual(result["status"], "delete_sent")
        self.assertEqual(self.command("gear-set-delete 2 confirm=1")["status"], "pending")
        self.world.send_packet.assert_called_once_with(packets.DELETE, bytes.fromhex("14 36 28"))
        self.sets.receive(packets.LOAD, ByteReader(bytes(3)))
        self.assertEqual(self.command("gear-sets")["sets"], [])

    def prepare_use(self):
        self.load()
        self.worn.pop(0)
        self.worn.pop(19)  # This fixture has only a backpack.
        self.worn[4] = ITEM + 3
        self.carried = [(255, 25, ITEM, 42, 1)]
        self.world.play.inventory = lambda: self.carried
        self.world.play.carried_slot_range = lambda bag: range(23, 39)
        self.world.play.is_dead = self.world.play.in_combat = lambda: False
        self.world.play.pending_worldport = None
        self.world.wild_battle = SimpleNamespace(active=False)

    def prepare_bonuses(self):
        self.prepare_use()
        # Head and the ignored necklace form a pair. The old chest will be removed.
        self.world.play.objs = {ITEM + i: SimpleNamespace(entry=42 + i) for i in (0, 1, 3)}
        records = {42: SimpleNamespace(item_set_id=8), 43: SimpleNamespace(item_set_id=8),
                   45: SimpleNamespace(item_set_id=9)}
        self.world.item_templates = SimpleNamespace(fetch=Mock(), records=records)
        self.world.client_catalog.lookup = lambda kind, key: {
            "id": key, "required_skill_id": None, "required_skill_rank": 0,
            "bonuses": [{"spell_id": key * 10, "pieces": 2 if key == 8 else 1}],
        } if kind == "item-set" else None

    def test_set_preview_counts_ignored_pieces_and_clears_without_transient_losses(self):
        self.prepare_bonuses()
        gained, lost = self.command("gear-set-use 2 preview=1")["set_changes"]
        self.assertEqual((gained["before"], gained["after"], gained["gained_spell_ids"]), (1, 2, [80]))
        self.assertEqual((lost["before"], lost["after"], lost["lost_spell_ids"]), (1, 0, [90]))
        self.world.item_templates.records[45].item_set_id = 8
        self.assertEqual(self.command("gear-set-use 2 preview=1")["set_changes"], [])
        self.world.send_packet.assert_not_called()

    def test_preview_missing_templates_and_changed_equipment(self):
        self.prepare_bonuses()
        self.world.item_templates.fetch.side_effect = ValueError()
        self.assertIsNone(self.command("gear-set-use 2 preview=1")["set_changes"])
        self.world.item_templates.fetch.side_effect = lambda *_: self.worn.pop(4)
        with self.assertRaisesRegex(ValueError, "equipment changed"):
            self.command("gear-set-use 2 preview=1")
        self.world.send_packet.assert_not_called()

    def test_use_packet_and_preview_keep_ignored_items_untouched(self):
        self.prepare_use()
        expected = (bytes((25, 255)) + bytes((255, 0)) * 18
                    + bytes.fromhex("62 02") + bytes(18) + bytes.fromhex("41 35 13 00"))
        preview = self.command("gear-set-use 2 preview=1")
        self.assertEqual((preview["status"], preview["planned_slots"]), ("preview", ["head", "chest"]))
        self.world.send_packet.assert_not_called()

        def equip(opcode, payload):
            self.assertEqual((opcode, payload), (0x036E, expected))
            self.sets.receive(packets.USE_RESULT, ByteReader(bytes([0])))

        def wait(done, timeout):
            self.assertFalse(done())
            self.worn[0] = ITEM
            self.assertFalse(done())
            del self.worn[4]
            return done()

        self.world.send_packet.side_effect = equip
        self.world.play._wait = wait
        result = self.command("gear-set-use 雨")
        self.assertEqual((result["status"], result["changed_slots"]), ("equipped", ["head", "chest"]))
        self.assertEqual(self.command("gear-set-use 2")["status"], "already_equipped")
        self.world.send_packet.assert_called_once()

    def test_missing_banked_or_ignored_items_and_full_bags_do_not_trigger_a_swap(self):
        self.prepare_use()
        self.carried.clear()
        result = self.command("gear-set-use 2")
        self.assertEqual((result["status"], result["missing_items"]),
                         ("missing_items", [{"slot": "head", "guid": str(ITEM)}]))
        self.worn[1] = ITEM
        self.assertEqual(self.command("gear-set-use 2")["status"], "ignored_slot_conflict")
        self.carried = [(255, slot, ITEM + slot, 40, 1) for slot in range(23, 39)]
        self.assertEqual(self.command("gear-set-use 4")["status"], "bag_full")
        self.world.send_packet.assert_not_called()

    def test_an_early_clear_needs_space_even_if_a_later_slot_will_free_it(self):
        self.prepare_use()
        self.worn = {0: ITEM + 4}
        self.carried += [(255, slot, ITEM + slot, 40, 1) for slot in range(23, 39) if slot != 25]
        self.sets.sets[4] = packets.GearSet(4, 4, "Test", "", (0, ITEM) + (0,) * 17)
        result = self.command("gear-set-use 4")
        self.assertEqual((result["status"], result["extra_bag_slots_needed"]), ("bag_full", 1))
        self.world.send_packet.assert_not_called()

    def test_partial_result_even_when_the_realm_returns_success(self):
        self.prepare_use()

        def swap(*args):
            self.worn[0] = ITEM
            self.world.inventory_failure = (50, (ITEM + 3, 0))
            self.sets.receive(packets.USE_RESULT, ByteReader(bytes([0])))

        self.world.send_packet.side_effect = swap
        result = self.command("gear-set-use 2")
        self.assertEqual((result["status"], result["result_code"], result["inventory_reason"]),
                         ("partial", 0, "inventory_full"))
        self.assertEqual(result["different_slots"], ["chest"])

    def test_ignore_stale_result_and_block_changes_in_combat(self):
        self.prepare_use()
        self.world.play.in_combat = lambda: True
        self.assertEqual(self.command("gear-set-use 2")["status"], "character_unavailable")
        self.world.send_packet.assert_not_called()
        self.world.play.in_combat = lambda: False
        self.sets.use_result = 0
        self.assertEqual(self.command("gear-set-use 2")["status"], "unconfirmed")
        self.assertIsNone(self.sets.use_result)
        self.world.send_packet.side_effect = lambda *_: self.sets.receive(packets.USE_RESULT, ByteReader(bytes([4])))
        self.assertEqual(self.command("gear-set-use 2")["status"], "rejected")
