import struct
import unittest
from unittest.mock import patch

from navpath import water
from wowcli.gameplay import swimming


class SwimmingTests(unittest.TestCase):
    def test_water_column_reads_height_samples_and_local_liquid_bounds(self):
        height = struct.pack("<4sIff", b"MHGT", 1, -50, -50)
        liquid = struct.pack("<4sHHBBBBf", b"MLIQ", 1, 2, 6, 4, 2, 2, 0)
        liquid += struct.pack("<4f", 4, 3, 2, 1)
        offset = water.FILE_HEADER.size
        tile = water.WaterTile(water.FILE_HEADER.pack(
            b"MAPS", 10, 18273, 0, 0, offset, len(height), offset + len(height), len(liquid), 0, 0,
        ) + height + liquid)
        self.assertEqual(tile.water_column(5.5, 6.25), (-50, 2))
        self.assertIsNone(tile.water_column(6.0, 6.25))

    def test_submerged_route_checks_the_middle_and_the_static_models(self):
        start, goal = (0, 0, -7), (6, 0, -7)
        with patch.object(water, "column_at", side_effect=lambda data, map_id, x, y:
                          (-20, -9 if 1 < x < 5 else 0)):
            self.assertEqual(swimming.path_status("data", None, 0, start, goal), "submerged_path_unavailable")
        with patch.object(water, "column_at", return_value=(-20, 0)), \
                patch.object(swimming.flight_route, "model_hit", return_value=object()):
            self.assertEqual(swimming.path_status("data", object(), 0, start, goal), "model_blocks_path")
