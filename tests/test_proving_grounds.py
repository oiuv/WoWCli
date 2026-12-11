import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader
from wowcli.gameplay import proving_grounds, start_timer


class ProvingGroundsTests(unittest.TestCase):
    def test_preparation_wave_and_repeat_use_new_achievement(self):
        tracker = proving_grounds.ProvingGrounds()
        world = SimpleNamespace(map_id=proving_grounds.MAP_ID, proving_grounds=tracker,
                                challenge_mode=Mock(), emit=Mock(),
                                achievements=SimpleNamespace(completed={8487: {}}))
        with patch.object(proving_grounds, "monotonic", return_value=100):
            start_timer.receive(world, ByteReader(struct.pack("<III", 10, 10, start_timer.CHALLENGE)))
        world.challenge_mode.observe_timer.assert_not_called()
        with patch.object(proving_grounds, "monotonic", return_value=105):
            self.assertEqual(tracker.snapshot(world)["preparation"]["remaining_ms"], 5000)
            tracker.observe_state(world, {"stage": 1, "wave": 5, "max_wave": 5, "medal": 1, "timer": 70})
        with patch.object(proving_grounds, "monotonic", return_value=107):
            self.assertEqual(tracker.snapshot(world)["wave"], {
                "number": 5, "maximum": 5, "medal": "bronze", "duration_ms": 70000, "remaining_ms": 68000,
            })
            tracker.observe_state(world, {"stage": 0, "wave": 0})
            self.assertEqual(tracker.snapshot(world)["status"], "ended")
            world.achievements.completed[8486] = {}
            self.assertEqual(tracker.snapshot(world)["last_attempt"]["new_achievement_ids"], [8486])
            tracker.observe_preparation(world, {"duration_ms": 10000, "remaining_ms": 10000})
            self.assertEqual(tracker.snapshot(world)["last_attempt"]["status"], "completed")
            tracker.observe_state(world, {"stage": 0, "wave": 0})
            self.assertEqual(tracker.snapshot(world)["status"], "ended")
            self.assertEqual(tracker.snapshot(world)["last_attempt"]["new_achievement_ids"], [])
