import struct
import unittest

from wowcli.client_data import ClientTable


class ClientTableTests(unittest.TestCase):
    def test_versioned_db2_range_and_copy_record(self):
        strings = b"\x00Sample\x00"
        blob = (
            struct.pack("<4s4I7I", b"WDB2", 1, 2, 8, len(strings), 0, 18414, 0, 5, 5, 0, 8)
            + bytes(6) + struct.pack("<II", 5, 1) + strings + struct.pack("<II", 8, 5)
        )
        table = ClientTable(blob)
        self.assertEqual(table.text(table.records[8], 1), "Sample")
