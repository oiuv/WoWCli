import struct
import unittest
from tempfile import TemporaryDirectory

from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay.encounter_journal import query


def add_rows(catalog, kind, rows):
    fields = len(rows[0])
    strings = bytearray(b"\0")
    records = bytearray()
    for row in rows:
        values = []
        for value in row:
            if isinstance(value, str):
                values.append(len(strings))
                strings += value.encode("utf-8") + b"\0"
            else:
                values.append(value)
        records += struct.pack(f"<{fields}I", *values)
    header = struct.pack("<4s4I", b"WDBC", len(rows), fields, fields * 4, len(strings))
    catalog.tables[kind] = ClientTable(header + records + strings), kind


class EncounterJournalTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.catalog = ClientCatalog(tmp.name)
        shared = 0xFFFFFFFF
        add_rows(self.catalog, "journal-tier", [(5, "Pandaria")])
        add_rows(self.catalog, "journal-tier-instance", [(5, 313), (5, 314)])
        add_rows(self.catalog, "journal-instance", [
            (313, 960, 0, 0, 0, 0, "玉龙寺", "Dungeon introduction"),
            (314, 961, 0, 0, 0, 0, "Stormstout Brewery", "Dungeon introduction"),
        ])
        add_rows(self.catalog, "journal-encounter", [
            (672, 0, 0, 0, 0, 100, 313, 0, shared, "Wise Mari", "Encounter description", 0),
            (674, 0, 0, 0, 0, 0, 313, 1, 2, "Heroic boss", "Heroic description", 0),
        ])
        add_rows(self.catalog, "journal-encounter-difficulty", [(1, 674, 2)])
        add_rows(self.catalog, "map-difficulty", [(1, 960, 1, 0, 0, 0, 0), (2, 960, 2, 0, 0, 0, 0)])
        add_rows(self.catalog, "difficulty", [(1, *([0] * 10), "Normal"), (2, *([0] * 10), "Heroic")])
        add_rows(self.catalog, "journal-section", [
            (100, 672, 103, 101, 0, 0, 0, 0, 1, "Phase", "Tank phase", shared, 0, 0),
            (101, 672, 102, 0, 100, 0, 0, 0, 2, "Adds", "Defeat the adds.", shared, 0, 0),
            (102, 672, 0, 0, 100, 1, 0, 0, 4, "Healer mechanic", "|cffff0000Heal|r the group.", 2, 0, 0),
            (103, 672, 0, 0, 0, 1, 0, 0, 16, "Wash Away", "Avoid $115167s1 damage.", shared, 0, 0),
        ])
        add_rows(self.catalog, "journal-section-difficulty", [(1, 102, 2)])
        add_rows(self.catalog, "journal-item", [
            (200, 672, 501, 1, shared, 0),
            (201, 672, 502, 2, shared, 0),
        ])
        add_rows(self.catalog, "journal-item-difficulty", [(1, 200, 1), (2, 201, 2)])

    def test_tier_links_and_current_difficulty(self):
        rows = query(self.catalog, ["instances"])["instances"]
        self.assertEqual([row["tiers"][0]["tier_id"] for row in rows], [5, 5])
        self.assertEqual(query(self.catalog, ["instances", "name=玉龙"])["instances"][0]["instance_id"], 313)
        context = {"map_id": 960, "instance_type": "dungeon", "difficulty_id": 1}
        instance = query(self.catalog, [], context)["instances"][0]
        self.assertEqual([e["encounter_id"] for e in instance["encounters"]], [672])
        heroic = query(self.catalog, ["map", "960", "difficulty=2"])["instances"][0]
        self.assertEqual([e["encounter_id"] for e in heroic["encounters"]], [672, 674])
        for args in (["map", "960"], ["instance", "313"], ["boss", "672"], ["loot", "672"]):
            with self.subTest(args=args):
                result = query(self.catalog, args + ["difficulty=14"])
                self.assertEqual(result["status"], "difficulty_unavailable")
                self.assertEqual(result["difficulty_source"], "explicit")

    def test_role_keeps_parent_and_loot_uses_exact_difficulty(self):
        result = query(self.catalog, ["boss", "672", "difficulty=2", "role=healer"])
        sections = result["encounter"]["sections"]
        self.assertEqual([(row["section_id"], row["parent_id"]) for row in sections],
                         [(100, None), (102, 100), (103, None)])
        self.assertEqual(sections[1]["description"], "Heal the group.")
        self.assertEqual(sections[2]["icons"], ["deadly"])
        result = query(self.catalog, ["loot", "672", "difficulty=2"])["encounter"]
        self.assertEqual([row["item_id"] for row in result["items"]], [502])
        self.assertIsNone(result["items"][0]["name"])
