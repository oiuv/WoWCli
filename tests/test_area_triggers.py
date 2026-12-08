import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from wowcli.client_data import ClientCatalog
from wowcli.gameplay.area_triggers import AreaTrigger, AreaTriggerTracker


class AreaTriggerTests(unittest.TestCase):
    def test_reads_build_18414_area_trigger_record(self):
        record = struct.pack(
            "<II3f3I5f3I",
            197, 0, -9796.18, 157.77, 25.39, 0, 0, 0,
            9.0, 12.0, 4.0, 6.0, 1.25, 1, 0, 0,
        )
        header = struct.pack("<4s4I", b"WDBC", 1, 16, len(record), 0)
        with TemporaryDirectory() as root:
            dbc = Path(root) / "dbc"
            dbc.mkdir()
            (dbc / "AreaTrigger.dbc").write_bytes(header + record)
            area, = ClientCatalog(root).area_triggers()
        self.assertEqual((area.id, area.map_id, area.shape, area.radius), (197, 0, 1, 9.0))
        self.assertAlmostEqual(area.center[0], -9796.18, places=2)
        self.assertAlmostEqual(area.center[1], 157.77, places=2)
        self.assertAlmostEqual(area.center[2], 25.39, places=2)
        self.assertEqual(area.box, (12.0, 4.0, 6.0))
        self.assertEqual(area.yaw, 1.25)

    def test_contains_matches_18414_server_shapes(self):
        sphere = AreaTrigger(197, 0, (0, 0, 0), 0, 9, (0, 0, 0), 0)
        self.assertTrue(sphere.contains((0, 0, 8)))
        self.assertFalse(sphere.contains((0, 0, 9)))

        box = AreaTrigger(198, 0, (0, 0, 0), 1, 0, (12, 4, 6), math.pi / 2)
        self.assertTrue(box.contains((0, 5, 3)))
        self.assertFalse(box.contains((5, 0, 3)))
        self.assertFalse(box.contains((0, 5, 4)))

        cylinder = AreaTrigger(199, 0, (0, 0, 0), 4, 9, (0, 0, 6), 0)
        self.assertTrue(cylinder.contains((8, 0, 6)))
        self.assertFalse(cylinder.contains((8, 0, -1)))
        self.assertFalse(cylinder.contains((9, 0, 0)))

    def test_only_sends_crossings_and_discards_previous_map(self):
        tracker = AreaTriggerTracker([
            AreaTrigger(197, 0, (0, 0, 0), 0, 9, (0, 0, 0), 0),
            AreaTrigger(198, 1, (0, 0, 0), 0, 9, (0, 0, 0), 0),
        ])
        self.assertEqual(tracker.observe(0, (10, 0, 0)), [])
        self.assertEqual(tracker.observe(0, (8, 0, 0)), [(197, True)])
        self.assertEqual(tracker.observe(0, (0, 0, 0)), [])
        self.assertEqual(tracker.observe(0, (10, 0, 0)), [(197, False)])
        self.assertEqual(tracker.observe(0, (8, 0, 0)), [(197, True)])
        self.assertEqual(tracker.observe(1, (8, 0, 0)), [(198, True)])
