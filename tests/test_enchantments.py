import json
import struct
from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import ByteReader
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import enchantments, equipment


def table(fields, rows, strings=b"\x00"):
    header = struct.pack("<4s4I", b"WDBC", len(rows), fields, fields * 4, len(strings))
    return ClientTable(header + b"".join(rows) + strings)


class EnchantmentTests(unittest.TestCase):
    def test_log_preserves_owner_caster_and_identity(self):
        data = struct.pack("<III", 41, 7, 121) + bytes.fromhex(
            "ff ff ff 10 22 39 13 24 37 14 32 26 20 30 34 15 27 33 25 29 19 35 16 12 17 36 23")
        row = enchantments.decode_enchantment(ByteReader(data))
        self.assertEqual(row, {"enchantment_id": 41, "slot": "engineering", "entry": 121,
                               "item_guid": str(0x1817161514131211), "owner_guid": str(0x2827262524232221),
                               "caster_guid": str(0x3837363534333231)})
        for invalid in (data + b"X", data[:4] + struct.pack("<I", 8) + data[8:], data[:12] + bytes(3)):
            with self.assertRaises(ValueError):
                enchantments.decode_enchantment(ByteReader(invalid))

    def test_enchantment_history_accepts_null_caster_and_filters_before_limit(self):
        manager = enchantments.Enchantments()
        world = SimpleNamespace(char_guid=0x0700000000000012, emit=Mock())

        def query(*args):
            manager.execute(world, None, (), "enchant-log", args)
            self.assertEqual(world.emit.call_args.args, ("enchant_log",))
            return json.loads(world.emit.call_args.kwargs["data"])["events"]

        header = struct.pack("<III", 41, 0, 57)
        removed = header + bytes.fromhex("40 01 50 a2 13 06 41")
        applied = header + bytes.fromhex("44 01 54 a2 06 13 12 06 41")
        manager.observe_enchantment(world, ByteReader(removed))
        manager.observe_enchantment(world, ByteReader(applied))
        self.assertEqual(world.emit.call_args.args, ("enchant_notice",))
        first, second = query()
        self.assertTrue(first["own_item"])
        self.assertIsNone(first["caster_guid"])
        self.assertEqual(second["caster_guid"], str(0x0700000000000013))
        self.assertEqual(second["item_guid"], str(0x40000000000000A3))
        world.char_guid = 99
        manager.observe_enchantment(world, ByteReader(applied[:15] + b"\xa3" + applied[16:]))
        self.assertFalse(query("limit=1")[0]["own_item"])
        self.assertEqual(query(second["item_guid"], "limit=1"), [second])
        self.assertEqual(query("limit=0"), [])
        for args in (("0",), ("-3",), (str(1 << 64),), ("limit=51",), ("4", "5")):
            with self.assertRaises(ValueError):
                query(*args)
        for _ in range(51):
            manager.observe_enchantment(world, ByteReader(removed))
        rows = query("limit=50")
        self.assertEqual((len(rows), rows[0]["sequence"], rows[-1]["sequence"]), (50, 5, 54))
        self.assertFalse(manager.timers)

    def test_temporary_cancel_matches_equipped_guid_and_never_targets_permanent_slot(self):
        slots = {15: 531}
        values = {100: 8, 103: 5, 104: 3600000}
        item = SimpleNamespace(entry=36, u32=lambda field: values.get(field, 0))
        me = SimpleNamespace(u64=lambda field: slots.get((field - 200) // 2, 0))
        play = SimpleNamespace(me=lambda: me, inventory=lambda: [], objs={531: item})
        world = SimpleNamespace(play=play, client_catalog=Mock(), send_packet=Mock())
        world.client_catalog.enchantment_details.return_value = None
        world.client_catalog.lookup.return_value = None
        manager = enchantments.Enchantments()
        manager.timers[531, 1] = (1, 0)

        def invoke(*args):
            return manager.cancel_temporary(world, 200, 100, 90, list(args))

        preview = invoke("mainhand")
        self.assertEqual(preview["command"], "enchant-cancel-temp 531 confirm=1")
        self.assertEqual(preview["temporary"]["enchantment_id"], 5)
        self.assertEqual(equipment.slot_number("offhand"), 16)
        with self.assertRaisesRegex(ValueError, "usage"):
            invoke("main-hand", "confirm=0")
        world.send_packet.assert_not_called()

        def wait(check, _timeout):
            self.assertFalse(check())
            del values[103]
            slots[15] = 123
            self.assertFalse(check())
            slots[15] = 531
            return check()

        play._wait = wait
        self.assertEqual(invoke("531", "confirm=1")["status"], "removed")
        self.assertNotIn((531, 1), manager.timers)
        self.assertEqual(invoke("main-hand", "confirm=1")["status"], "no_temporary_enchant")
        self.assertEqual(values[100], 8)
        world.send_packet.assert_called_once_with(0x024B, struct.pack("<I", 15))

    def test_temporary_cancel_rejects_a_carried_item(self):
        play = SimpleNamespace(me=lambda: None, inventory=lambda: [(255, 23, 42, 36, 1)],
                               objs={42: SimpleNamespace(entry=36)})
        world = SimpleNamespace(play=play, send_packet=Mock())
        with self.assertRaisesRegex(ValueError, "equipped gear"):
            enchantments.Enchantments().cancel_temporary(world, 200, 100, 90, ["42", "confirm=1"])
        world.send_packet.assert_not_called()

    def test_preview_uses_profession_scaling_limits_and_formats_description(self):
        columns = [0] * 26
        columns[0], columns[2], columns[5], columns[8], columns[11] = 4643, 5, 160, 3, 1
        columns[13], columns[19], columns[21] = 0x20, 90, -4
        columns[23] = struct.unpack("<i", struct.pack("<f", 1.0))[0]
        data = {
            "item-enchantment": table(26, [struct.pack("<26i", *columns)], b"\x00+$k1 Agility\x00"),
            "enchantment-scaling": table(2, [struct.pack("<If", 1459, 6), struct.pack("<If", 1489, 160)]),
        }
        catalog = ClientCatalog()
        catalog._table = lambda kind: (data[kind], kind)
        self.assertEqual(catalog.enchantment_details(4643, 60)["description"], "+6 Agility")
        detail = catalog.enchantment_details(4643, 95)
        self.assertEqual(detail["description"], "+160 Agility")
        self.assertEqual(detail["effects"], [{"index": 1, "type": 5, "stat_id": 3, "amount": 160, "scaling_level": 90}])

    def test_enchant_timer_correlates_owner_and_gear(self):
        raw = bytes.fromhex("4011 01000000 182241 100e0000")
        self.assertEqual(enchantments.decode_timer(ByteReader(raw)), (0x4000000000000023, 0x19, 1, 3600))

    def test_profession_spell_and_scroll_receipts_have_correct_slots(self):
        catalog = SimpleNamespace(
            spell_enchantments={1: ((53, 2, 10),), 2: ((54, 3, 0),), 3: ((156, 4, 0),), 4: ((53, 5, 0),)},
            enchantment_details=lambda id_, _: ({
                "id": id_, "skill_id": 202 if id_ == 5 else 0, "effects": [{"index": 1, "type": 7 if id_ == 5 else 5}],
            }),
        )
        self.assertEqual(enchantments.spell_recipe(catalog, (1,), 90)[0]["scroll_entry"], 10)
        self.assertEqual([enchantments.spell_recipe(catalog, (s,), 90)[1] for s in range(1, 5)], [0, 1, 6, 7])

    def test_scroll_confirmation_requires_the_exact_target_and_consumed_item(self):
        state = [0, 2]
        target_obj = SimpleNamespace(u32=lambda field: state[0] if field == 100 else 0)
        target = equipment.OwnedItem(1, target_obj, 255, 4, 1)
        source = equipment.OwnedItem(2, SimpleNamespace(entry=74708, u32=lambda _: 0), 255, 25, 2)
        player = SimpleNamespace(objs={1: target_obj}, inventory=lambda: [(255, 25, 2, 74708, state[1])],
                                 combat=SimpleNamespace(
                                     blocking_cooldown=Mock(return_value=None), observe_item_cast=Mock()))
        world = SimpleNamespace(play=player, char_guid=19, client_catalog=None, use_item_on=Mock(),
                                casts=SimpleNamespace(expect=Mock(return_value=nullcontext(2)), result=None))

        def wait(predicate, timeout):
            self.assertFalse(predicate())
            state[0] = 4419
            self.assertFalse(predicate())
            state[1] -= 1
            self.assertTrue(predicate())

        player._wait = wait
        result = enchantments.Enchantments().apply(world, target, source, {"spell_id": 104395, "id": 4419,
                                                                           "slot": "permanent"}, 0, 100, False, 200)
        self.assertEqual((result["status"], result["consumed"]), ("applied", 1))
        world.use_item_on.assert_called_once_with(255, 25, 2, 255, 4, 1, cast_count=2)

    def test_temporary_enhancement_can_spend_a_signed_charge_without_consuming_stack(self):
        state = {"id": 0, "charges": 0xFFFFFFFB}
        weapon = SimpleNamespace(u32=lambda field: state["id"] if field == 103 else 0)
        oil = SimpleNamespace(entry=20746, u32=lambda field: state["charges"] if field == 200 else 0)
        target = equipment.OwnedItem(1, weapon, 255, 15, 1)
        source = equipment.OwnedItem(2, oil, 255, 25, 1)
        player = SimpleNamespace(objs={1: weapon, 2: oil}, inventory=lambda: [(255, 25, 2, oil.entry, 1)],
                                 combat=SimpleNamespace(blocking_cooldown=Mock(return_value=None),
                                                        observe_item_cast=Mock()))
        world = SimpleNamespace(play=player, char_guid=19, client_catalog=None, use_item_on=Mock(),
                                casts=SimpleNamespace(expect=Mock(return_value=nullcontext(2)), result=None))

        def wait(predicate, timeout):
            state["id"] = 2626
            self.assertFalse(predicate())
            state["charges"] = 0xFFFFFFFC
            self.assertTrue(predicate())

        player._wait = wait
        result = enchantments.Enchantments().apply(
            world, target, source, {"spell_id": 25119, "id": 2626, "slot": "temporary"}, 1, 100, False, 200
        )
        self.assertEqual((result["status"], result["consumed"], result["charges_spent"]), ("applied", 0, 1))
