from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import storm_earth_fire


class StormEarthFireTests(unittest.TestCase):
    def test_conflicting_assignment_blocks_targeted_recall_before_cast(self):
        enemy = SimpleNamespace(kind="unit", entry=94, attackable=lambda: True, alive=lambda: True)
        play = SimpleNamespace(objs={8: enemy})
        world = SimpleNamespace(play=play, char_guid=4)
        before = {"spirit_count": 1, "spirits": [{"guid": "12", "target_guid": "8", "current_target_guid": "9"}]}
        with (patch.object(storm_earth_fire.targeting, "resolve", return_value=8),
              patch.object(storm_earth_fire.reactions.Reactions, "describe",
                           return_value={"from_you": {"reaction": "hostile"}})):
            result = storm_earth_fire._targeted(world, None, None, "recall", "8", False, 6, before,
                                               {"request_sent": False}, lambda: True)
        self.assertEqual(result["status"], "assignments_conflict")
        self.assertFalse(result["request_sent"])

    def test_new_assignment_at_cap_stops_before_server_toggle(self):
        enemy = SimpleNamespace(kind="unit", entry=94, attackable=lambda: True, alive=lambda: True)
        play = SimpleNamespace(objs={8: enemy})
        world = SimpleNamespace(play=play, char_guid=4)
        before = {"spirit_count": 2, "spirits": [{"guid": "10", "target_guid": "6", "current_target_guid": "6"},
                                                 {"guid": "12", "target_guid": "7", "current_target_guid": None}]}
        with (patch.object(storm_earth_fire.targeting, "resolve", return_value=8),
              patch.object(storm_earth_fire.reactions.Reactions, "describe",
                           return_value={"from_you": {"reaction": "hostile"}})):
            result = storm_earth_fire._targeted(world, None, None, "send", "8", False, 6, before,
                                               {"request_sent": False}, lambda: True)
        self.assertEqual(result["status"], "at_cap")
        self.assertFalse(result["request_sent"])
