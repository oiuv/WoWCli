import math
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.cli import SMSG_NEW_WORLD, WorldClient
from wowcli.client_data import ClientCatalog
from wowcli.gameplay.area_triggers import AreaTrigger, AreaTriggerTracker


class AreaTriggerTests(unittest.TestCase):
    def test_return_to_original_map_does_not_emit_a_stale_portal_exit(self):
        with patch("wowcli.cli.socket.create_connection"):
            world = WorldClient("localhost", 8085, b"test" * 10, "test")
        world.send_packet = Mock()
        world.emit = Mock()
        world.map_id = 1
        world.char_guid = 7
        gate = AreaTrigger(5462, 1, (0, 0, 0), 0, 3, (0, 0, 0), 0)
        hatchery = AreaTrigger(6215, 1, (40, 0, 0), 0, 3, (0, 0, 0), 0)
        tracker = world._walk_trigger_tracker = AreaTriggerTracker([gate, hatchery])
        world._at_inside.add(5462)
        self.assertEqual(tracker.observe(1, gate.center), [(5462, True)])

        # The player uses another transfer without walking on the intermediate map.
        for map_id in (571, 1):
            world.auto(SMSG_NEW_WORLD, struct.pack("<fIfff", 30, map_id, 0, 0, 0))
        self.assertFalse(world._at_inside)
        self.assertEqual(tracker.observe(1, hatchery.center), [(6215, True)])
        self.assertEqual(tracker.observe(1, (32, 0, 0)), [(6215, False)])

    def test_exit_points_leave_rotated_boxes_and_round_triggers_nearest_first(self):
        for shape in (0, 1, 4):
            trigger = AreaTrigger(1, 0, (0, 0, 0), shape, 4, (8, 6, 4), 0.82)
            points = trigger.exit_points((2, 0, 0), 1.5)
            self.assertEqual(len(points), 4 if shape == 1 else 8)
            self.assertTrue(all(not trigger.contains(p) for p in points))
            distances = [(p[0] - 2) ** 2 + p[1] ** 2 for p in points]
            self.assertEqual(distances[0], min(distances))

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

    def test_crosses_thin_rotated_box_between_samples(self):
        box = AreaTrigger(1, 0, (0.5, 0, 0), 1, 0, (0.05, 0.1, 1), math.pi / 6)
        self.assertTrue(box.crosses_path([(0, 0, 0), (1, 0, 0)]))
        self.assertFalse(box.crosses_path([(0, 0, 1), (1, 0, 1)]))

    def test_path_checks_curved_volumes_with_the_server_boundary_rules(self):
        sphere = AreaTrigger(1, 0, (0.5, 0, 0), 0, 0.1, (0, 0, 0), 0)
        self.assertTrue(sphere.crosses_path([(0, 0, 0), (1, 0, 0)]))
        self.assertFalse(sphere.crosses_path([(0, 0.1, 0), (1, 0.1, 0)]))

        cylinder = AreaTrigger(2, 0, (0.5, 0, 0), 4, 0.1, (0, 0, 0.5), 0)
        self.assertTrue(cylinder.crosses_path([(0, 0, 0.5), (1, 0, 0.5)]))
        self.assertTrue(cylinder.crosses_path([(0.5, 0, -1), (0.5, 0, 1)]))
        self.assertFalse(cylinder.crosses_path([(0, 0, 0.6), (1, 0, 0.6)]))
        self.assertFalse(cylinder.crosses_path([(0.5, 0.1, -1), (0.5, 0.1, 1)]))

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
        tracker.reset()
        self.assertEqual(tracker.observe(1, (10, 0, 0)), [])
        self.assertEqual(tracker.observe(1, (8, 0, 0)), [(198, True)])

    def test_deferring_one_enter_preserves_other_crossings(self):
        start, inside = (10, 0, 0), (2, 0, 0)
        tracker = AreaTriggerTracker([
            AreaTrigger(4560, 530, (0, 0, 0), 0, 5, (0, 0, 0), 0),
            AreaTrigger(9, 530, (0, 0, 0), 0, 4, (0, 0, 0), 0),
        ])
        self.assertEqual(tracker.observe(530, start), [])
        self.assertEqual(tracker.observe(530, inside, defer_enter=4560), [(9, True)])
        self.assertEqual(tracker.observe(530, inside), [(4560, True)])
        self.assertEqual(tracker.observe(530, inside), [])
        self.assertEqual(tracker.observe(530, start, defer_enter=4560), [(9, False), (4560, False)])

    def test_explicit_walk_uses_shared_trigger_tracking_during_and_after_movement(self):
        depot = AreaTrigger(9012, 1105, (0.0, 0.0, 0.0), 0, 5.0, (0, 0, 0), 0)
        events = []
        world = SimpleNamespace(
            pos=(-7.0, 0.0, 0.0), map_id=1105, char_guid=1, move_guid=None, on_transport=False,
            play=SimpleNamespace(
                posture=SimpleNamespace(stand_for_movement=lambda world: None),
                on_taxi=lambda: False, is_dead=lambda: False,
            ),
            _walk_trigger_tracker=AreaTriggerTracker([depot]), _mguid=lambda: 1,
            _move_ts=lambda: 1, _transport_tuple=lambda: None,
            send_packet=lambda *args: None, emit=lambda *args, **kwargs: None,
            pump=lambda *args, **kwargs: [], areatrigger=lambda trigger, entered: events.append((trigger, entered)),
        )
        world._observe_walk_area_triggers = lambda: WorldClient._observe_walk_area_triggers(world)
        WorldClient.move_walk(world, [(8.0, 0.0, 0.0)], speed=4.0)
        self.assertEqual(events, [(9012, True), (9012, False)])
        WorldClient.move_walk(world, [(4.5, 0.0, 0.0)], speed=4.0)
        self.assertEqual(events[-1], (9012, True))
