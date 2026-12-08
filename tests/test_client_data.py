import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from wowcli.client_data import ClientCatalog, ClientTable


class ClientTableTests(unittest.TestCase):
    def test_versioned_db2_range_and_copy_record(self):
        strings = b"\x00Sample\x00"
        blob = (
            struct.pack("<4s4I7I", b"WDB2", 1, 2, 8, len(strings), 0, 18414, 0, 5, 5, 0, 8)
            + bytes(6) + struct.pack("<II", 5, 1) + strings + struct.pack("<II", 8, 5)
        )
        table = ClientTable(blob)
        self.assertEqual(table.text(table.records[8], 1), "Sample")


    def test_spell_global_recovery_joins_categories_and_cooldowns(self):
        with TemporaryDirectory() as root:
            dbc = Path(root) / "dbc"
            dbc.mkdir()
            spell = [0] * 25
            spell[0], spell[13], spell[15] = 105361, 24815, 9093
            records = {
                "Spell": spell,
                "SpellCategories": [24815, 105361, 0, 47, 1, 0, 0, 1, 133, 0],
                "SpellCooldowns": [9093, 105361, 0, 0, 0, 1000],
            }
            for table, fields in records.items():
                header = struct.pack("<4sIIII", b"WDBC", 1, len(fields), len(fields) * 4, 0)
                (dbc / (table + ".dbc")).write_bytes(header + struct.pack(f"<{len(fields)}I", *fields))
            self.assertEqual(ClientCatalog(root).spell_global_recovery(105361), (133, 1000))
