import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli


class CombatTimeoutTests(unittest.TestCase):
    def test_kill_deadline_caps_nested_waits_and_releases_the_session(self):
        cases = (
            ("kill", ["42", "timeout=2"], False, 1, "fight"),
            ("kill", ["42", "timeout=2"], True, 1, "corpse_run"),
            ("collect", ["77", "from=42", "timeout=2"], True, 1, "corpse_run"),
            ("kill", ["42", "timeout=2"], False, 3, "_cast_result"),
        )
        for verb, arguments, dead, player_class, expected_operation in cases:
            with self.subTest(verb=verb, recovering=dead, player_class=player_class):
                world = cli.WorldClient.__new__(cli.WorldClient)
                world._action_deadline = None
                world.s = object()
                world.cast = Mock()
                world.attack_stop = Mock()
                world.cancel_auto_repeat = Mock()
                play = cli.PlayState.__new__(cli.PlayState)
                play.w = world
                play.roll = SimpleNamespace(active=False, tick=Mock())
                play.knockback = SimpleNamespace(active=False, tick=Mock())
                play.tick = Mock()
                play.auto_shot = {17}
                play.vehicle = False
                play.char_class = player_class
                play.known_spells = {883}
                play.controlled_guid = Mock(return_value=None)
                play._cast_result = Mock(side_effect=lambda *_: world.pump(30))
                play.item_count = Mock(return_value=0)
                play.max_deaths = 3
                play.is_dead = Mock(return_value=dead)
                play.attackers = Mock(return_value=[])
                play.me = Mock(return_value=None)
                play.nearest = Mock(return_value=SimpleNamespace(guid=17, short=lambda: "target"))
                play.fight = Mock(side_effect=lambda *_: world.pump(30))
                play.corpse_run = Mock(side_effect=lambda *_: world.pump(30))
                play.stuck = Mock(side_effect=SystemExit(3))
                world.play = play
                elapsed = 0.0

                def select_wait(_read, _write, _error, seconds):
                    nonlocal elapsed
                    elapsed += seconds
                    return [], [], []

                with ExitStack() as patches:
                    patches.enter_context(patch.object(cli.time, "monotonic", side_effect=lambda: elapsed))
                    patches.enter_context(patch.object(cli.select, "select", side_effect=select_wait))
                    patches.enter_context(patch.dict(cli.os.environ, HEADLESS_PET="1"))
                    emit = patches.enter_context(patch.object(cli.session, "emit_data"))
                    with self.assertRaises(SystemExit) as error:
                        cli.run_play_verb(world, None, verb, arguments)
                    self.assertEqual(error.exception.code, 3)
                    self.assertEqual(elapsed, 2.0)
                    self.assertIsNone(world._action_deadline)
                    world.pump(1.0)
                    self.assertEqual(elapsed, 3.0)

                getattr(play, expected_operation).assert_called_once()
                world.attack_stop.assert_called_once()
                world.cancel_auto_repeat.assert_called_once()
                self.assertFalse(play.auto_shot)
                emit.assert_called_once_with(world, "combat_timeout", {
                    "verb": verb, "entry": 42, "kills": 0, "timeout": 2.0,
                })
                play.stuck.assert_called_once_with(verb, arguments, "timeout kills=0", None)
