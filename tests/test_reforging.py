import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import ByteReader, MvReader, TrackedObject, UF_ITEM_MODIFIERS_MASK, packed_guid, po_read_values
from wowcli.gameplay import equipment, item_templates, reforging


class ReforgeTests(unittest.TestCase):
    def test_reforge_request_encodes_rule_position_and_sparse_vendor_guid(self):
        vendor = 0xF130004500230001
        body = reforging.encode_request(packed_guid, vendor, 139, 255, 4)
        self.assertEqual(body, bytes.fromhex("8b000000ff000000040000004f4431 22 f0 00"))

    def test_observe_changes_to_compact_item_modifier_slots(self):
        item = TrackedObject(1, 1)
        mask = (1 << UF_ITEM_MODIFIERS_MASK).to_bytes(12, "little")

        def apply(values, packed):
            packet = (b"\x03" + mask + struct.pack("<I", values) + b"\x01\x01\x00\x00\x00\x01"
                      + struct.pack("<I", (1 << len(packed)) - 1)
                      + struct.pack(f"<{len(packed)}I", *packed))
            reader = MvReader(packet)
            static, dynamic = po_read_values(reader)
            self.assertEqual(reader.p, len(packet))
            item.fields.update(static)
            item.dynamic_fields.update(dynamic)

        apply(0b101, (139, 445))
        self.assertEqual((item.item_modifier(0), item.item_modifier(1), item.item_modifier(2)), (139, 0, 445))
        apply(0b100, (445,))
        self.assertEqual((item.item_modifier(0), item.item_modifier(2)), (0, 445))

    def test_preview_uses_first_template_stat_and_excludes_existing_destination(self):
        template = item_templates.ItemTemplate("Robe", (2, 4, 0), 4848, 0, ((32, 718), (32, 1), (49, 627)))
        rules = {138: (32, 0.4, 49, 1.0), 139: (32, 0.4, 36, 1.0), 140: (36, 0.4, 37, 1.0)}
        present, choices = reforging.stat_options(template, {}, rules, False)
        self.assertEqual(present, ["crit", "mastery"])
        choice, = choices
        self.assertEqual((choice["id"], choice["source_amount"], choice["converted"], choice["gained"]),
                         (139, 718, 287, 287))
        _, choices = reforging.stat_options(template, {36: 500}, rules, True)
        suffix_choice, = choices
        self.assertEqual((suffix_choice["id"], suffix_choice["converted"]), (140, 200))

    def test_preview_reads_the_item_level_bonus_not_the_presence_of_an_upgrade_track(self):
        reforge = reforging.Reforging()
        item = SimpleNamespace(entry=85990, u32=lambda _: 0, item_modifier=lambda index: 445 if index == 2 else 0)
        target = equipment.OwnedItem(9, item, 255, 4, 1)
        template = item_templates.ItemTemplate("Robe", (2, 4, 0), 4848, 0, ((32, 718),))
        catalog = SimpleNamespace(item_upgrade_bonus=Mock(return_value=0))
        templates = SimpleNamespace(fetch=Mock(), records={85990: template})
        world = SimpleNamespace(item_templates=templates, client_catalog=catalog, dungeon_difficulty=1)
        rules = {139: (32, 0.4, 36, 1.0)}

        preview = reforge.options(world, None, target, rules, 0, 0, 0)
        self.assertEqual(preview["options"][0]["converted"], 287)
        catalog.item_upgrade_bonus.assert_called_with(445)
        catalog.item_upgrade_bonus.return_value = 8
        preview = reforge.options(world, None, target, rules, 0, 0, 0)
        self.assertEqual(preview["options"][0]["from"], "crit")
        self.assertNotIn("converted", preview["options"][0])

    def test_reforge_waits_for_the_modifier_and_debit_after_server_accepts(self):
        reforge = reforging.Reforging()
        values = {"modifier": 0, "money": 70000}
        item = SimpleNamespace(item_modifier=lambda _: values["modifier"])
        target = equipment.OwnedItem(1, item, 255, 4, 1)
        npc = SimpleNamespace(guid=2, entry=3)
        player = SimpleNamespace(me=lambda: SimpleNamespace(u64=lambda _: values["money"]), objs={1: item})
        world = SimpleNamespace(play=player, send_packet=Mock())

        def wait(predicate, timeout):
            reforge.receive(ByteReader(b"\x80"))
            self.assertFalse(predicate())
            values["modifier"] = 139
            self.assertFalse(predicate())
            values["money"] -= 12000
            self.assertTrue(predicate())

        player._wait = wait
        result = reforge.apply(world, packed_guid, target, npc, 0, 139, {139: (32, 0.4, 36, 1.0)})
        self.assertEqual((result["status"], result["cost_copper"], result["active"]["id"]), ("reforged", 12000, 139))
        world.send_packet.assert_called_once()
