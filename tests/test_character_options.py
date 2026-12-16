import json
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import character_options as options
from wowcli.cli import run_verb
from wowcli.client_data import ClientCatalog
from wowcli.packet import BitWriter


def auth(queued=False, named=True):
    bits = BitWriter()
    bits.bit(1)
    bits.bits(int(named), 21)
    if named:
        bits.bits(3, 8)
        bits.bits(2, 8)
        bits.bit(1)
    bits.bits(2, 23)
    bits.bits(0, 25)
    bits.bits(3, 23)
    bits.bit(0)
    bits.bit(queued)
    if queued:
        bits.bit(1)
    data = bits.flush() + (struct.pack("<I", 123) if queued else b"")
    if named:
        data += struct.pack("<I", 2) + b"A BAB"
    data += bytes([0, 1, 1, 24, 1, 25, 4, 10, 0, 1])
    return data + struct.pack("<IBIIBIIIB", 0, 3, 0, 0, 4, 0, 0, 0, 12)


def labels(directory, filename, fields, column, rows):
    strings = bytearray(b"\0")
    records = bytearray()
    for key, text in rows.items():
        row = [0] * fields
        row[0], row[column] = key, len(strings)
        strings.extend(text.encode("utf-8") + b"\0")
        records.extend(struct.pack("<" + "I" * fields, *row))
    header = struct.pack("<4s4I", b"WDBC", len(rows), fields, fields * 4, len(strings))
    (directory / filename).write_bytes(header + records + strings)


class CharacterOptionsTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.directory = Path(tmp.name) / "dbc"
        self.directory.mkdir()
        self.world = SimpleNamespace(client_catalog=ClientCatalog(tmp.name), emit=Mock(),
                                     character_availability=options.parse_auth(auth()))

    def install_tables(self):
        labels(self.directory, "ChrRaces.dbc", 36, 14, {1: "Human", 24: "熊猫人"})
        labels(self.directory, "ChrClasses.dbc", 18, 3, {1: "Warrior", 10: "Monk"})
        pairs = [(1, 1), (24, 1), (24, 10), (25, 10), (24, 3)]
        header = struct.pack("<4s4I", b"WDBC", len(pairs), 3, 8, 1)
        data = b"".join(struct.pack("<IBBxx", i, *pair) for i, pair in enumerate(pairs))
        (self.directory / "CharBaseInfo.dbc").write_bytes(header + data + b"\0")

    def test_auth_lists_with_queue_and_realm_name_variants(self):
        for queued in (True, False):
            for named in (True, False):
                result = options.parse_auth(auth(queued, named))
                self.assertEqual(result["races"], {1: 0, 24: 1, 25: 1})
                self.assertEqual(result["classes"], {10: 4, 1: 0})
                self.assertEqual((result["active_expansion"], result["server_expansion"]), (3, 4))

    def test_unsupported_optional_fields_do_not_block_normal_handshake(self):
        data = auth()
        for i in range(len(data)):
            self.assertIsNone(options.parse_auth(data[:i]))
        for raw in (b"\0", bytes([255]) * 64, data + b"\0", data[:-1] + b"\1"):
            self.assertIsNone(options.parse_auth(raw))
        self.world.character_availability = None
        self.assertEqual(options.run(self.world), 1)

    def test_filter_joins_only_creation_races_and_advertised_classes(self):
        self.install_tables()
        result = options.describe(self.world)
        self.assertEqual(result["combination_count"], 3)
        self.assertEqual(result["races"][1]["class_ids"], [1, 10])
        self.assertEqual(result["races"][1]["faction"], "neutral")
        self.assertEqual(result["races"][0]["faction"], "alliance")
        self.assertEqual(options.describe(self.world, 1, 10)["combination_count"], 0)
        run_verb(self.world, None, "character-options class=10", strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("character_options",))
        data = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual([row["name"] for row in data["races"]], ["熊猫人"])
        self.assertEqual([row["name"] for row in data["classes"]], ["Monk"])
        self.assertFalse(data["classes"][0]["meets_expansion"])

    def test_missing_or_malformed_pairs_never_expand_into_all_combinations(self):
        for bad in (None, b"bad", struct.pack("<4s4I", b"WDBC", 0, 3, 12, 0)):
            if bad:
                (self.directory / "CharBaseInfo.dbc").write_bytes(bad)
            result = options.describe(self.world)
            self.assertEqual(result["status"], "partial")
            self.assertIn("CharBaseInfo.dbc", result["missing_tables"])
            self.assertIsNone(result["races"][0]["class_ids"])
            self.assertIsNone(result["combination_count"])
            self.assertEqual([r["id"] for r in result["races"]], [1, 24])

    def test_creation_appearance_uses_compatible_sections_and_model_features(self):
        self.install_tables()
        # CharSections columns are ID, race, gender, section, three textures, flags, style and color.
        sections = [
            (1, 1, 0, 0, 0, 0, 0, 17, 0, 2), (2, 1, 0, 1, 0, 0, 0, 1, 3, 2),
            (3, 1, 0, 0, 0, 0, 0, 5, 0, 9), (4, 1, 0, 1, 0, 0, 0, 5, 6, 9),
            (5, 1, 0, 3, 0, 0, 0, 17, 4, 3), (6, 1, 0, 3, 0, 0, 0, 18, 6, 3),
            (7, 1, 1, 3, 0, 0, 0, 17, 5, 2),
        ]
        features = [(1, 1, 0, 2, 0, 0, 0, 0, 0), (2, 1, 1, 5, 0, 0, 0, 0, 0)]
        for name, rows in (("CharSections.dbc", sections), ("CharacterFacialHairStyles.dbc", features)):
            columns = len(rows[0])
            header = struct.pack("<4s4I", b"WDBC", len(rows), columns, columns * 4, 1)
            data = b"".join(struct.pack("<" + "I" * columns, *row) for row in rows)
            (self.directory / name).write_bytes(header + data + b"\0")

        run_verb(self.world, None, "character-options race=1 class=1 gender=0", strict=True)
        appearance = json.loads(self.world.emit.call_args.kwargs["data"])["appearance"]
        self.assertEqual(appearance["faces_by_skin"], {"2": [3]})
        self.assertEqual(appearance["colors_by_hair_style"], {"4": [3]})
        self.assertEqual(appearance["facial_hair"], [2])
        self.assertEqual(self.world.client_catalog.creation_appearance(1, 0, 6)["faces_by_skin"],
                         {2: [3], 9: [6]})

    def test_bad_filters(self):
        for cmd in ("race=25", "race=0", "race=2 race=3", "class=22", "name=monk", "class=bad"):
            with self.subTest(cmd=cmd), self.assertRaises(ValueError):
                options.execute(self.world, cmd.split())
