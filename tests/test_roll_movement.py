import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import roll_movement


PLAYER = 1
ORIGIN = (10.0, 20.0, 3.0)


class RollMovementTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(
            pos=ORIGIN, orientation=0.0, char_guid=PLAYER, map_id=1,
            move_guid=None, on_transport=False, move_stop=Mock(), emit=Mock(),
            move_forward=Mock(side_effect=self.move_forward), _observe_walk_area_triggers=Mock(),
        )
        self.auras = {PLAYER: {1: (100.0, {"spell_id": roll_movement.AURA_ID, "remaining_ms": 800})}}
        self.play = SimpleNamespace(
            w=self.world, pos_corrected=0, knockback=SimpleNamespace(active=False), rooted=False, vehicle=False, own_spline=None,
            extra_move_flags=0, is_dead=lambda: False, on_taxi=lambda: False,
            run_speed=Mock(return_value=20.0), combat=SimpleNamespace(auras=self.auras),
            nav_path=Mock(return_value=([ORIGIN, (16.0, 20.0, 3.3), (26.0, 20.0, 3.8)], "ok")),
        )
        self.roll = roll_movement.RollMovement(self.play)
        clock = patch.object(roll_movement.time, "monotonic", return_value=100.0)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def move_forward(self, pos, heading, *, start=False):
        self.world.pos = pos

    def event(self):
        name = self.world.emit.call_args.args[0]
        self.assertEqual(name, "roll_movement")
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_own_aura_starts_once_and_moves_at_observed_speed_until_removed(self):
        self.roll.observe_aura()
        self.roll.observe_aura()
        self.world.move_forward.assert_called_once_with(ORIGIN, 0.0, start=True)
        self.clock.return_value = 100.11
        self.roll.tick()
        self.assertAlmostEqual(self.world.pos[0], 12.2)
        self.assertAlmostEqual(self.world.pos[2], 3.11)
        self.play.run_speed.return_value = 10.0
        self.clock.return_value = 100.22
        self.roll.tick()
        self.assertAlmostEqual(self.world.pos[0], 13.3)

        self.auras[PLAYER].clear()
        self.roll.observe_aura()
        self.roll.tick()
        self.assertFalse(self.roll.active)
        self.world.move_stop.assert_called_once_with()
        self.assertEqual(self.event()["distance_yards"], 3.3)

    def test_missing_ground_path_leaves_character_at_origin(self):
        self.play.nav_path.return_value = (None, "nopath")
        self.roll.observe_aura()
        self.roll.observe_aura()
        self.assertFalse(self.roll.active)
        self.world.move_forward.assert_not_called()
        self.world.emit.assert_called_once()
        self.assertEqual(self.event()["status"], "blocked")

    def test_path_stops_before_detours_and_drops(self):
        straight = (11.0, 20.0, 3.4)
        for unsafe in ((12.0, 20.5, 3.4), (12.0, 20.0, 0.0)):
            with self.subTest(unsafe=unsafe):
                distances, points = roll_movement.forward_track(ORIGIN, 0, [ORIGIN, straight, unsafe])
                self.assertEqual(distances, [0.0, 1.0])
                self.assertEqual(points, [ORIGIN, straight])

    def test_server_position_correction_cancels_without_sending_stale_motion(self):
        self.roll.observe_aura()
        self.play.pos_corrected += 1
        self.world.pos = (30.0, 20.0, 3.0)
        self.clock.return_value = 100.12
        self.roll.tick()
        self.assertFalse(self.roll.active)
        self.world.move_forward.assert_called_once()
        self.world.move_stop.assert_not_called()
        self.assertEqual(self.event()["reason"], "control-changed")
        self.assertEqual(self.event()["end"], list(ORIGIN))
