import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import combat_rest


class CombatTimeoutTests(unittest.TestCase):
    def test_rest_limit_is_per_command_and_validated(self):
        play = SimpleNamespace(me=lambda: SimpleNamespace(health=58, max_health=100), rest_s=45)
        for value in ("0", ".25", "4"):
            limit = combat_rest.parse_limit("kill", ["rest=" + value], {"rest": value}, False)
            self.assertEqual(combat_rest.duration(play, limit), float(value))
        self.assertEqual(combat_rest.duration(play, None), 45)
        play.me = lambda: SimpleNamespace(health=60, max_health=100)
        self.assertEqual(combat_rest.duration(play, 8), 0)
        for value in ("NaN", "inf", "-1", "no"):
            with self.assertRaisesRegex(ValueError, "rest="):
                combat_rest.parse_limit("kill", ["rest=" + value], {"rest": value}, False)
        for verb, args, options, careful in (
            ("kill", ["rest=3", "rest=2"], {"rest": "2"}, False),
            ("kill", ["rest=3"], {"rest": "3", "guid": "1"}, False),
            ("kill", ["rest=3"], {"rest": "3"}, True),
            ("collect", ["rest=3"], {"rest": "3", "go": "1"}, False),
        ):
            with self.assertRaisesRegex(ValueError, "rest="):
                combat_rest.parse_limit(verb, args, options, careful)

    def test_fractional_rest_ends_on_recovery_or_attack(self):
        player = SimpleNamespace(health=10, max_health=101)
        world = SimpleNamespace(emit=Mock(), pump=Mock())
        play = SimpleNamespace(w=world, me=lambda: player, is_dead=lambda: False, attackers=lambda: [])
        with patch.object(combat_rest.time, "monotonic", side_effect=[0, 0, .25]):
            combat_rest.recover(play, "kill", 42, .25)
        world.pump.assert_called_once_with(.25)
        world.pump.reset_mock()
        world.pump.side_effect = lambda _: setattr(player, "health", 91)
        combat_rest.recover(play, "kill", 42, 10)
        world.pump.assert_called_once()
        world.pump.reset_mock()
        player.health = 10
        play.attackers = lambda: [1]
        combat_rest.recover(play, "kill", 42, 10)
        world.pump.assert_not_called()

    def test_kill_deadline_caps_nested_waits_and_releases_the_session(self):
        cases = (
            ("kill", ["42", "timeout=2"], False, 1, "fight"),
            ("kill", ["42", "timeout=2"], False, 1, "rest"),
            ("kill", ["42", "rest=.25", "timeout=2"], False, 1, "search"),
            ("collect", ["77", "from=42", "rest=3", "timeout=2"], False, 1, "rest"),
            ("kill", ["42", "timeout=2"], True, 1, "corpse_run"),
            ("collect", ["77", "from=42", "timeout=2"], True, 1, "corpse_run"),
            ("kill", ["42", "timeout=2"], False, 3, "_cast_result"),
        )
        for verb, arguments, dead, player_class, expected_operation in cases:
            with self.subTest(verb=verb, recovering=dead, player_class=player_class):
                world = cli.WorldClient.__new__(cli.WorldClient)
                world.map_id = 0
                world.combat_log = cli.combat_log.CombatLog()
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
                low = SimpleNamespace(health=59, max_health=100)
                play.rest_s = 45
                play.me = Mock(return_value=low if expected_operation in ("rest", "search") else None)
                play.nearest = Mock(return_value=SimpleNamespace(guid=17, entry=42, short=lambda: "target"))
                if expected_operation == "search":
                    play.nearest.return_value = None
                    play.objects_of = Mock(return_value=[object()])
                play.fight = Mock(side_effect=lambda *_, **kw: world.pump(30))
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

                if expected_operation == "search":
                    play.fight.assert_not_called()
                    self.assertGreater(play.nearest.call_count, 1)
                    self.assertEqual([c.args[1] for c in emit.call_args_list], ["combat_rest", "combat_timeout"])
                    self.assertNotIn("phase", emit.call_args.args[2])
                    continue
                if expected_operation == "rest":
                    play.fight.assert_not_called()
                    self.assertEqual(emit.call_count, 2)
                    limit = 45 if verb == "kill" else 3
                    self.assertEqual(emit.call_args_list[0].args, (world, "combat_rest", {
                        "verb": verb, "entry": 42, "health": 59, "max_health": 100,
                        "resume_health": 90, "max_seconds": limit,
                    }))
                    emit.assert_called_with(world, "combat_timeout", {
                        "verb": verb, "entry": 42, "kills": 0, "timeout": 2.0,
                        "phase": "resting", "health": 59, "max_health": 100, "resume_health": 90,
                    })
                    play.stuck.assert_called_once_with(verb, arguments, "timeout kills=0", None)
                    continue
                getattr(play, expected_operation).assert_called_once()
                world.attack_stop.assert_called_once()
                world.cancel_auto_repeat.assert_called_once()
                self.assertFalse(play.auto_shot)
                emit.assert_called_once_with(world, "combat_timeout", {
                    "verb": verb, "entry": 42, "kills": 0, "timeout": 2.0,
                })
                play.stuck.assert_called_once_with(verb, arguments, "timeout kills=0", None)
