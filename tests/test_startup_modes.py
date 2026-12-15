import io
import unittest
from contextlib import redirect_stderr
from unittest.mock import Mock, patch

from wowcli import cli


class StartupModeTests(unittest.TestCase):
    def parse(self, *options):
        with patch("sys.argv", ["wowcli", "--account", "tester", "--password", "", *options]), \
                patch.object(cli, "_load_local_defaults", return_value={}), \
                patch.object(cli, "_stall_watchdog_start"), \
                patch.object(cli.plugins, "load"), patch.object(cli, "_run_client") as run:
            cli.main()
            return run.call_args.args[0]

    def test_play_persists_by_default_even_with_startup_commands(self):
        for options in ((), ("--cmd", "play", "--step", "state"), ("--script", "login.txt"),
                        ("--interactive", "--reconnect", "3")):
            with self.subTest(options=options):
                args = self.parse(*options)
                self.assertEqual(args.cmd, "play")
                self.assertTrue(args.interactive)
                self.assertFalse(args.batch)

    def test_finite_play_and_handshake_modes_are_explicit(self):
        args = self.parse("--batch", "--step", "state")
        self.assertTrue(args.batch)
        self.assertFalse(args.interactive)
        self.assertEqual(args.hold, 0)
        self.assertEqual(self.parse("--batch", "--hold", "5").hold, 5)
        for verb in ("test", "login", "characters", "botchecks"):
            args = self.parse("--cmd", verb)
            self.assertEqual(args.cmd, verb)
            self.assertFalse(args.interactive)

    def test_ambiguous_startup_modes_fail_before_login(self):
        for options in (("--interactive", "--batch"), ("--cmd", "login", "--interactive"),
                        ("--cmd", "test", "--batch"), ("--once",), ("--hold", "60"),
                        ("--batch", "--reconnect", "3"),
                        ("--queue", "2"), ("--reconnect", "-1")):
            with self.subTest(options=options), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                self.parse(*options)
            self.assertEqual(error.exception.code, 2)

    def test_failure_while_running_startup_steps_still_closes_the_play_session(self):
        args = self.parse("--step", "state")
        world = Mock(char_guid=7)
        world.char_enum.return_value = [{"name": "Aster", "guid": 7, "level": 20, "flags": 0,
                                         "customization_flags": 0, "race": 1, "class": 2,
                                         "map": 0, "zone": 12, "slot": 0}]
        world.player_login.return_value = True
        world.s.fileno.return_value = 5
        world.logout.return_value = True
        with patch.object(cli, "auth_login"), patch.object(cli, "_open_world", return_value=world), \
                patch.object(cli, "_play_in_world", side_effect=ValueError("bad startup command")), \
                self.assertRaisesRegex(ValueError, "bad startup command"):
            cli._run_client(args)
        world.logout.assert_called_once()
        world.s.close.assert_called_once()
        self.assertIsNone(cli._PUMP_CLIENT)
