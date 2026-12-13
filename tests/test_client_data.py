import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from wowcli.client_data import ClientCatalog, ClientTable


class ClientTableTests(unittest.TestCase):
    def test_currency_caps_keep_raw_units_alongside_precision(self):
        with TemporaryDirectory() as data:
            folder = Path(data) / "dbc"
            folder.mkdir()
            row = struct.pack("<12I", 392, 2, 0, 0, 0, 0, 0, 400099, 20000, 8, 0, 0)
            table = struct.pack("<4s4I", b"WDBC", 1, 12, len(row), 1) + row + bytes(1)
            (folder / "CurrencyTypes.dbc").write_bytes(table)
            info = ClientCatalog(data).lookup("currency", 392)
            self.assertEqual((info["precision"], info["total_cap_raw"], info["week_cap_raw"]), (100, 400099, 20000))

    def test_versioned_db2_range_and_copy_record(self):
        strings = b"\x00Sample\x00"
        blob = (
            struct.pack("<4s4I7I", b"WDB2", 1, 2, 8, len(strings), 0, 18414, 0, 5, 5, 0, 8)
            + bytes(6) + struct.pack("<II", 5, 1) + strings + struct.pack("<II", 8, 5)
        )
        table = ClientTable(blob)
        self.assertEqual(table.text(table.records[8], 1), "Sample")


    def test_holiday_names_and_descriptions_have_independent_keys_and_can_be_missing(self):
        def table(values, text=b""):
            strings = b"\0" + text + b"\0"
            row = struct.pack(f"<{len(values)}I", *values)
            return struct.pack("<4s4I", b"WDBC", 1, len(values), len(row), len(strings)) + row + strings

        with TemporaryDirectory() as data:
            folder = Path(data) / "dbc"
            folder.mkdir()
            catalog = ClientCatalog(data)
            self.assertEqual(catalog.holiday_text(141), {"name": None, "description": None})
            values = [0] * 55
            values[0], values[49], values[50] = 141, 14, 13
            (folder / "Holidays.dbc").write_bytes(table(values))
            (folder / "HolidayNames.dbc").write_bytes(table([14, 1], b"Feast of Winter Veil"))
            self.assertEqual(catalog.holiday_text(141), {"name": "Feast of Winter Veil", "description": None})
            (folder / "HolidayDescriptions.dbc").write_bytes(table([13, 1], b"A visitor"))
            self.assertEqual(catalog.holiday_text(141)["description"], "A visitor")
            self.assertIsNone(catalog.holiday_text(423)["name"])

    def test_lock_skill_requires_skill_key_type(self):
        fields = [0] * 33
        fields[0] = 77
        fields[1:4] = [1, 2, 2]
        fields[9:12] = [2, 3, 2]
        fields[17:20] = [300, 25, 15]
        data = struct.pack("<4s4I33I", b"WDBC", 1, 33, 132, 0, *fields)
        catalog = ClientCatalog()
        catalog.tables["lock"] = (ClientTable(data), "Lock.dbc")
        self.assertEqual(catalog.lock_skills(77), [(3, 25), (2, 15)])
        self.assertEqual(catalog.lock_skills(200), [])

    def test_destination_only_spell_checks_both_targets_and_all_active_effects(self):
        def row(index, spell, a, b, difficulty=0):
            fields = [0] * 30
            fields[0:3] = index, difficulty, 32
            fields[25:28] = a, b, spell
            return struct.pack("<30I", *fields)

        records = [row(1, 133556, 87, 0), row(2, 42, 0, 87), row(3, 42, 89, 0, 1),
                   row(4, 43, 87, 6), row(5, 44, 87, 0), row(6, 44, 0, 89)]
        header = struct.pack("<4s4I", b"WDBC", len(records), 30, 120, 0)
        with TemporaryDirectory() as directory:
            catalog = ClientCatalog(directory)
            self.assertFalse(catalog.destination_only_spell(133556))
            catalog.tables["spell-effects"] = (ClientTable(header + b"".join(records)), "SpellEffect.dbc")
            self.assertTrue(catalog.destination_only_spell(133556))
            self.assertTrue(catalog.destination_only_spell(42))
            for spell in (43, 44, 999):
                self.assertFalse(catalog.destination_only_spell(spell))

    def test_spell_global_recovery_joins_categories_and_cooldowns(self):
        with TemporaryDirectory() as root:
            dbc = Path(root) / "dbc"
            dbc.mkdir()
            spell = [0] * 25
            spell[0], spell[13], spell[15] = 105361, 24815, 9093
            records = {
                "Spell": spell,
                "SpellCategories": [24815, 105361, 0, 47, 1, 0, 0, 1, 133, 0],
                "SpellCooldowns": [9093, 105361, 0, 4500, 8000, 1000],
            }
            for table, fields in records.items():
                header = struct.pack("<4sIIII", b"WDBC", 1, len(fields), len(fields) * 4, 0)
                (dbc / (table + ".dbc")).write_bytes(header + struct.pack(f"<{len(fields)}I", *fields))
            catalog = ClientCatalog(root)
            self.assertEqual(catalog.spell_global_recovery(105361), (133, 1000))
            self.assertEqual(catalog.spell_category_recovery(105361), (47, 4500))
            self.assertEqual(catalog.spell_cooldown_category(105361), 47)
            self.assertEqual(catalog.spell_recovery_ms(105361), 8000)


    def test_profession_recipes_join_only_learned_recipe_spells(self):
        def dbc(rows, strings=b""):
            count, fields = len(rows), len(rows[0])
            header = struct.pack("<4s4I", b"WDBC", count, fields, fields * 4, len(strings))
            data = b"".join(struct.pack(f"<{fields}I", *row) for row in rows)
            return ClientTable(header + data + strings)

        catalog = ClientCatalog()
        spell = [0] * 25
        spell[0], spell[1], spell[19] = 3275, 1, 105
        cast = [0] * 30
        cast[0], cast[2], cast[11], cast[27] = 1029, 24, 1251, 3275
        reagent = [0] * 19
        reagent[0], reagent[1], reagent[9] = 105, 2589, 1
        catalog.tables = {
            "spell": (dbc([spell], b"\x00Linen Bandage\x00"), "Spell.dbc"),
            "spell-effects": (dbc([cast]), "SpellEffect.dbc"),
            "spell-reagents": (dbc([reagent]), "SpellReagents.db2"),
            "skill-abilities": (dbc([[1838, 129, 3275, 0, 0, 1] + [0] * 7]), "SkillLineAbility.dbc"),
        }
        self.assertEqual(catalog.profession_recipes(129, {3273}), [])
        self.assertEqual(catalog.profession_recipes(129, {3273, 3275}), [
            {"spell_id": 3275, "skill_id": 129, "name": "Linen Bandage", "minimum_rank": 1,
             "materials": [{"item_id": 2589, "required_count": 1}], "product_item_ids": [1251],
             "variable_product": False, "may_discover": False},
        ])
