import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import item_sets


def table(fields, values, text):
    row = [values.get(i, 0) for i in range(fields)]
    strings = b"\0" + text.encode("utf-8") + b"\0"
    header = struct.pack("<4s4I", b"WDBC", 1, fields, 4 * fields, len(strings))
    return ClientTable(header + struct.pack(f"<{fields}I", *row) + strings)


class ItemSetTests(unittest.TestCase):
    def test_lookup_keeps_thresholds_paired_across_empty_slots(self):
        catalog = ClientCatalog()
        items = table(134, {0: 16730, 100: 1, 114: 189}, "Breastplate of Valor")
        sets = table(37, {0: 189, 1: 1, 2: 16730, 4: 16731, 19: 30770, 26: 29092,
                          27: 4, 34: 2, 35: 197, 36: 300}, "Example")
        catalog.tables = {"item": (items, "Item-sparse.db2"), "item-set": (sets, "ItemSet.dbc"),
                          "spell": (table(4, {0: 29092, 1: 1}, "Armor"), "Spell.dbc"),
                          "skill": (table(3, {0: 197, 2: 1}, "Tailoring"), "SkillLine.dbc")}
        self.assertEqual(catalog.lookup("item", 16730)["item_set_id"], 189)
        row = item_sets.definition(catalog, 189)
        self.assertEqual((row["name"], row["item_ids"]), ("Example", [16730, 16731]))
        self.assertEqual(row["bonuses"], [{"pieces": 2, "spell_id": 29092, "name": "Armor"},
                                          {"pieces": 4, "spell_id": 30770, "name": None}])
        self.assertEqual((row["required_skill_id"], row["required_skill_rank"], row["required_skill_name"]),
                         (197, 300, "Tailoring"))
        self.assertEqual(item_sets.definition(catalog, 999), {"id": 999, "status": "not_found"})
        self.assertIsNone(item_sets.definition(catalog, 0))

    def worn_world(self):
        # Two distinct instances of the same template and one non-set piece.
        slots = {0: 29, 1: 31, 3: 33}
        skill = cli.UF_PLAYER_SKILLS
        values = {skill: 165 | (197 << 16), skill + 128: 500 | (290 << 16),
                  skill + 320: 5 << 16, skill + 384: 5 << 16}
        player = SimpleNamespace(u64=lambda key: slots.get((key - cli.UF_PLAYER_INV_SLOTS) // 2, 0),
                                 u32=lambda key: values.get(key, 0))
        items = {29: SimpleNamespace(entry=51), 31: SimpleNamespace(entry=52), 33: SimpleNamespace(entry=51)}
        templates = Mock()
        templates.records = {51: SimpleNamespace(item_set_id=9, name="Piece"),
                             52: SimpleNamespace(item_set_id=0, name="Other")}
        combat = Mock()
        combat.snapshot.return_value = {"auras": [{"spell_id": 29092}]}
        play = SimpleNamespace(me=lambda: player, objs=items, combat=combat, known_spells={29092})
        catalog = ClientCatalog()
        catalog.tables["item-set"] = table(37, {0: 9, 1: 1, 2: 50, 19: 29092, 20: 30770,
                                                27: 2, 28: 4, 35: 197, 36: 300}, "Example"), "ItemSet.dbc"
        catalog.tables["skill"] = table(3, {0: 197, 2: 1}, "Tailoring"), "SkillLine.dbc"
        catalog.tables["spell"] = table(4, {0: 29092, 1: 1}, "Armor"), "Spell.dbc"
        world = SimpleNamespace(play=play, char_guid=11, item_templates=templates, emit=Mock(),
                                client_catalog=catalog)
        return world, slots, values

    def check_sets(self, world, args=""):
        cli.run_verb(world, None, "set-bonuses " + args, strict=True)
        self.assertEqual(world.emit.call_args.args, ("set_bonuses",))
        return json.loads(world.emit.call_args.kwargs["data"])["sets"]

    def test_counts_realm_instances_and_distinguishes_bonus_from_observed_aura(self):
        world, slots, values = self.worn_world()
        row, = self.check_sets(world)
        self.assertEqual(row["equipped_count"], 2)
        self.assertEqual([r["guid"] for r in row["equipped"]], ["29", "33"])
        self.assertEqual((row["skill_rank"], row["skill_met"]), (300, True))
        self.assertEqual([b["spell_known"] for b in row["bonuses"]], [True, False])
        self.assertEqual([(b["missing_pieces"], b["eligible"], b["aura_observed"]) for b in row["bonuses"]],
                         [(0, True, True), (2, False, False)])
        values.pop(cli.UF_PLAYER_SKILLS + 320)
        row, = self.check_sets(world, "9")
        self.assertEqual((row["skill_rank"], row["skill_met"]), (295, False))
        self.assertFalse(row["bonuses"][0]["eligible"])
        slots.clear()
        self.assertEqual(self.check_sets(world), [])
        row, = self.check_sets(world, "9")
        self.assertEqual((row["equipped_count"], row["bonuses"][0]["missing_pieces"]), (0, 2))

    def test_unmet_skill_does_not_predict_a_lost_bonus(self):
        world, _, values = self.worn_world()
        values.clear()
        change, = item_sets.changes(world, {0: 51, 3: 51}, {3: 51}, cli.UF_PLAYER_SKILLS)
        self.assertFalse(change["skill_met"])
        self.assertEqual(change["lost_spell_ids"], [])
        self.assertEqual((change["before"], change["after"]), (2, 1))

    def test_refuses_incomplete_or_changed_equipment(self):
        world, slots, _ = self.worn_world()
        slots[1] = 888
        with self.assertRaisesRegex(ValueError, "waiting for equipped item"):
            self.check_sets(world)
        slots[1] = 31
        world.item_templates.fetch.side_effect = lambda *_: slots.pop(1)
        with self.assertRaisesRegex(ValueError, "equipment changed"):
            self.check_sets(world)
        world.emit.assert_not_called()

    def test_only_one_positive_set_id(self):
        world, _, _ = self.worn_world()
        for args in ("0", "-1", "9 10", "4294967296", "abc"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.check_sets(world, args)
        world.item_templates.fetch.assert_not_called()

    def test_wrong_table_layout_preserves_realm_id_without_guessing(self):
        catalog = ClientCatalog()
        catalog.tables["item-set"] = table(36, {0: 7}, ""), "ItemSet.dbc"
        with self.assertRaisesRegex(ValueError, "37-column"):
            catalog.lookup("item-set", 7)
        self.assertEqual(item_sets.definition(catalog, 7), {"id": 7, "status": "data_unavailable"})
