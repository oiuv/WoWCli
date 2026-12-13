import struct
import unittest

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

    def test_wrong_table_layout_preserves_realm_id_without_guessing(self):
        catalog = ClientCatalog()
        catalog.tables["item-set"] = table(36, {0: 7}, ""), "ItemSet.dbc"
        with self.assertRaisesRegex(ValueError, "37-column"):
            catalog.lookup("item-set", 7)
        self.assertEqual(item_sets.definition(catalog, 7), {"id": 7, "status": "data_unavailable"})
