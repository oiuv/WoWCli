import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import combat_rest


class ManualRestTests(unittest.TestCase):
    def setUp(self):
        self.player = SimpleNamespace(health=51, max_health=101)
        self.play = Mock(rest_s=45, vehicle=None)
        self.play.me.return_value = self.player
        self.play.attackers.return_value = []
        self.play.hit_recently.return_value = False
        self.play.is_dead.return_value = False
        self.play.in_combat.return_value = False
        self.play.w.play = self.play
        self.elapsed = 0.0
        self.play.w.pump.side_effect = self.wait
        clock = patch.object(combat_rest.time, "monotonic", side_effect=lambda: self.elapsed)
        env = patch.dict(os.environ, {"HEADLESS_EAT": "0"})
        for fixture in (clock, env):
            fixture.start()
            self.addCleanup(fixture.stop)

    def wait(self, duration):
        self.elapsed += duration

    def rest(self, *args):
        with patch.object(cli.session, "emit_data") as emit:
            self.assertTrue(cli.run_play_verb(self.play.w, None, "rest", list(args)))
        emit.assert_called_once()
        world, event, result = emit.call_args.args
        self.assertIs(world, self.play.w)
        self.assertEqual(event, "rest_result")
        return result

    def test_fractional_wait_is_not_rounded_up_to_a_second(self):
        result = self.rest("max=1.25")
        self.assertEqual(result["status"], "timed_out")
        self.assertEqual(result["resume_health"], 96)
        self.assertEqual(result["elapsed_seconds"], 1.25)
        self.assertEqual([c.args[0] for c in self.play.w.pump.call_args_list], [1, .25])

    def test_recovery_tracks_changes_to_maximum_and_initial_health(self):
        def heal(duration):
            self.wait(duration)
            self.player.max_health = 110
            self.player.health += 20

        self.play.w.pump.side_effect = heal
        result = self.rest("full=.8")
        self.assertEqual(result["status"], "recovered")
        self.assertEqual((result["initial_health"], result["health"]), (51, 91))
        self.assertEqual((result["resume_health"], result["max_health"]), (88, 110))
        self.assertEqual(result["elapsed_seconds"], 2)
        self.assertEqual(self.rest("full=.8")["status"], "ready")
        self.assertEqual(self.rest("max=0")["status"], "timed_out")
        self.assertEqual(self.elapsed, 2)

    def test_health_fraction_has_no_binary_rounding_error(self):
        self.player.health, self.player.max_health = 14, 100
        result = self.rest("full=.14", "max=0")
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["resume_health"], 14)

    def test_combat_damage_and_death_stop_waiting_without_a_corpse_run(self):
        self.play.in_combat.side_effect = [False, True]
        self.assertEqual(self.rest()["status"], "in_combat")
        self.play.in_combat.side_effect = None
        self.play.hit_recently.return_value = True
        self.assertEqual(self.rest()["status"], "recent_hit")
        self.play.is_dead.return_value = True
        self.assertEqual(self.rest()["status"], "dead")
        self.play.corpse_run.assert_not_called()
        self.play.me.return_value = None
        self.assertEqual(self.rest()["status"], "unavailable")
        self.assertEqual(self.elapsed, 1)

    def test_food_is_opt_in_and_cannot_extend_the_explicit_limit(self):
        self.play.find_item.return_value = (255, 24, 77, 1)
        self.rest("max=.25")
        self.play.find_item.assert_not_called()
        with patch.dict(os.environ, {"HEADLESS_EAT": "1"}):
            self.rest("max=0")
            self.play.find_item.assert_not_called()
            result = self.rest("max=1.5")
        self.assertEqual(result["food_requested"], 117)
        self.play.w.use_item.assert_called_once_with(255, 24, 77)
        self.assertEqual(result["elapsed_seconds"], 1.5)

    def test_malformed_limits_and_extra_arguments_fail_before_waiting(self):
        for args in (("full=0",), ("full=1.1",), ("full=nan",), ("max=-1",), ("max=inf",),
                     ("max=nan",), ("max=1", "max=2"), ("1",), ("timeout=2",)):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.rest(*args)
        self.play.w.pump.assert_not_called()
        self.play.corpse_run.assert_not_called()
