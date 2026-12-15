import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import cast_control, cast_move, casting


class CastMoveTests(unittest.TestCase):
    def setUp(self):
        self.origin = (1, 2, 3)
        self.endpoint = (1, 15, 3)
        self.play = SimpleNamespace(teleport_arrival=None, pending_worldport=None, known_spells={116},
                                    cast_control=SimpleNamespace(active=None, ended_channel=None),
                                    combat=SimpleNamespace(blocking_cooldown=Mock(return_value=None)))
        self.casts = casting.CastConfirmation()
        self.world = SimpleNamespace(play=self.play, map_id=0, char_guid=7, orientation=0, pos=self.origin,
                                     casts=self.casts, cast=Mock(), client_catalog=None)
        plan = patch.object(cast_move.directional_step, "plan",
                            return_value=({"status": "ready"}, ([0, 13], [self.origin, self.endpoint], lambda: 7)))
        plan.start()
        self.addCleanup(plan.stop)

    def execute(self, preview=False):
        return cast_move._run(self.world, None, 116, 9, None, "left", 13, preview, 4)

    def confirm(self):
        self.casts.result = {"status": "executed", "spell_id": 116}

    def test_reports_position_when_execution_is_observed_in_motion(self):
        def follow(world, *args, start_action, stop_reason, **options):
            start_action()
            world.pos = (1, 10, 3)
            self.confirm()
            self.assertIsNone(stop_reason())
            world.pos = self.endpoint
            self.assertIsNone(stop_reason())
            return {"status": "moved", "position": world.pos}

        self.play._wait = lambda predicate, *args, **options: predicate()
        with patch.object(cast_move.foot_path, "follow", side_effect=follow):
            result = self.execute()
        self.assertTrue(result["confirmed_while_moving"])
        self.assertEqual(result["execution_position"], (1, 10, 3))
        self.assertEqual(result["moved_before_execution_yards"], 8)
        self.assertEqual(result["movement"]["position"], self.endpoint)

    def test_execution_after_movement_is_preserved_without_in_motion_confirmation(self):
        self.play.cast_control.ended_channel = cast_control.SpellActivity("channel", 116, None, 1500, 0, "interrupted")
        def follow(world, *args, start_action, stop_reason, **options):
            start_action()
            world.pos = self.endpoint
            self.assertIsNone(stop_reason())
            return {"status": "moved", "position": world.pos}

        def wait(predicate, *args, **options):
            self.confirm()
            return predicate()

        self.play._wait = wait
        with patch.object(cast_move.foot_path, "follow", side_effect=follow):
            result = self.execute()
        self.assertEqual(result["status"], "executed")
        self.assertFalse(result["confirmed_while_moving"])
        self.assertNotIn("execution_position", result)

    def test_channel_observed_in_motion_is_distinct_from_execution_at_start(self):
        def follow(world, *args, start_action, stop_reason, **options):
            start_action()
            self.confirm()
            activity = cast_control.SpellActivity("channel", 116, self.casts.sequence, 4000, 0)
            self.play.cast_control.active = activity
            self.assertIsNone(stop_reason())
            world.pos = self.endpoint
            self.assertIsNone(stop_reason())
            activity.outcome = "ended"
            self.play.cast_control.active = None
            self.play.cast_control.ended_channel = activity
            return {"status": "moved", "position": world.pos}

        self.play._wait = lambda predicate, *args, **options: predicate()
        with patch.object(cast_move.foot_path, "follow", side_effect=follow):
            result = self.execute()
        self.assertFalse(result["confirmed_while_moving"])
        self.assertTrue(result["channel"]["observed_while_moving"])
        self.assertEqual(result["channel"]["status"], "ended")
        self.assertEqual(result["channel"]["remaining_ms"], 0)

    def test_preview_does_not_move_or_cast(self):
        with patch.object(cast_move.foot_path, "follow") as follow:
            result = self.execute(preview=True)
        self.assertEqual(result["status"], "ready")
        self.assertFalse(result["request_sent"])
        self.world.cast.assert_not_called()
        follow.assert_not_called()
