import struct
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from navpath import water
from wowcli.gameplay import swimming
from wowcli.gameplay.area_triggers import AreaTrigger, AreaTriggerTracker


class SwimmingTests(unittest.TestCase):
    @staticmethod
    def swimmer(tracker):
        world = SimpleNamespace(
            pos=(0, 0, -5), orientation=0, map_id=0,
            play=SimpleNamespace(extra_move_flags=0, pos_corrected=0, pending_worldport=None,
                                 rooted=False, is_dead=lambda: False, swim_speed=lambda: 4.0),
            move_stop=Mock(),
        )
        transitions = []

        def forward(position, *_args, **_options):
            world.pos = position

        def observe():
            changes = tracker.observe(world.map_id, world.pos)
            transitions.extend(changes)
            return bool(changes)

        world.move_forward = forward
        world._observe_walk_area_triggers = observe
        world.pump = Mock()
        return world, transitions

    def test_normal_swimming_reports_enter_and_leave_once(self):
        trigger = AreaTrigger(5877, 0, (4, 0, -5), 0, 1.1, (0, 0, 0), 0)
        world, transitions = self.swimmer(AreaTriggerTracker([trigger]))
        result = swimming._swim(world, (8, 0, -5), time.monotonic() + 10)
        self.assertEqual(result, "arrived")
        self.assertEqual(transitions, [(5877, True), (5877, False)])
        self.assertEqual(world.pos, (8, 0, -5))
        world.move_stop.assert_called_once_with()

    def test_waits_for_position_change_at_the_last_trigger_sample(self):
        trigger = AreaTrigger(1, 0, (4, 0, -5), 0, 0.5, (0, 0, 0), 0)
        world, transitions = self.swimmer(AreaTriggerTracker([trigger]))

        def pump(_seconds):
            if transitions:
                world.pos = (80, 0, -5)
                world.play.pos_corrected += 1

        world.pump.side_effect = pump
        result = swimming._swim(world, (4, 0, -5), time.monotonic() + 10)
        self.assertEqual(result, "position_changed")
        self.assertEqual(transitions, [(1, True)])
        self.assertEqual(world.pos, (80, 0, -5))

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
