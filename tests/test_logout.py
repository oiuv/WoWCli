import io
import json
import struct
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli, session
from wowcli.gameplay import cutscenes


class LogoutTests(unittest.TestCase):
    def test_logout_refusal_reports_the_realm_reason_and_resets_on_success(self):
        world = cli.WorldClient.__new__(cli.WorldClient)
        world.s, world.char_guid = Mock(), 3
        world.play = Mock()
        world.send_packet, world.read_packet, world.auto = Mock(), Mock(), Mock()
        with patch.object(cli.select, "select", return_value=([world.s], [], [])), patch.object(cli, "log"):
            for code, label in [(1, "combat"), (2, "duel_or_freeze"), (3, "falling"), (14, "unknown")]:
                world.read_packet.return_value = (cli.SMSG_LOGOUT_RESPONSE, struct.pack("<IB", code, 0))
                self.assertEqual(session.logout_result(world),
                                 {"confirmed": False, "status": "refused", "reason_code": code, "reason": label})
            world.read_packet.side_effect = [(cli.SMSG_LOGOUT_RESPONSE, bytes(5)), (cli.SMSG_LOGOUT_COMPLETE, b"")]
            self.assertEqual(session.logout_result(world), {"confirmed": True, "status": "complete"})
            self.assertIsNone(world.logout_refusal)
            world.send_packet.assert_called_with(cli.CMSG_LOGOUT_REQUEST)

    def test_new_character_finishes_playback_before_leaving_even_during_the_first_tick(self):
        for trigger, kind in cutscenes.TRIGGERS.items():
            with self.subTest(kind=kind), patch.object(cli, "log"), patch.object(cutscenes, "monotonic") as clock:
                world = cli.WorldClient.__new__(cli.WorldClient)
                world.s, world.char_guid = Mock(), 3
                world.send_packet, world.auto = Mock(), Mock()
                world.read_packet = Mock(return_value=(cli.SMSG_LOGOUT_COMPLETE, b""))
                world.play = cli.PlayState.__new__(cli.PlayState)
                world.play.w = world
                world.client_catalog, world.emit = Mock(), Mock()
                world.client_catalog.cinematic_cameras.return_value = None
                playback = world.play.cutscenes = cutscenes.Cutscenes()
                clock.return_value = 100
                playback.receive(world, trigger, struct.pack("<I", 81))
                world.send_packet.reset_mock()
                clock.return_value = 101
                playback.tick(world)
                world.send_packet.assert_not_called()
                with patch.object(cli.select, "select", return_value=([world.s], [], [])):
                    self.assertTrue(world.logout())
                clock.return_value = 104
                playback.tick(world)
                self.assertEqual([call.args for call in world.send_packet.call_args_list],
                                 [(cutscenes.COMPLETE[kind], b""), (cli.CMSG_LOGOUT_REQUEST,)])

    def test_unknown_counter_stops_before_world_entry(self):
        args = SimpleNamespace(cmd="play", trace=False, host="realm", auth_port=3724,
                               account="sample", password="", char="91872")
        world = Mock()
        world.char_enum.return_value = [{"name": "Aster", "guid": 7, "level": 20}]
        with patch.object(cli, "auth_login"), patch.object(cli, "_open_world", return_value=world), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(cli._run_client(args), 1)
        world.player_login.assert_not_called()
        world.bind_character.assert_not_called()
        world.s.close.assert_called_once()

    def test_relog_rechecks_the_fresh_roster_before_reentry(self):
        world = Mock(char_guid=7, char_name="Aster")
        world.logout.return_value = True
        new = Mock()
        new.char_enum.return_value = []
        args = SimpleNamespace(host="realm", auth_port=3724, world_port=8085, account="sample",
                               password="", realm=1, interactive=True)
        with patch.object(cli, "auth_login"), patch.object(cli, "WorldClient", return_value=new), \
                patch.object(cli, "log"), self.assertRaisesRegex(ConnectionError, "roster is empty"):
            cli.relog_client(world, args, wait=0)
        new.player_login.assert_not_called()
        new.s.close.assert_called_once()
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "login_failed")

    def _exit(self, confirmed, code=0, map_id=0):
        args = SimpleNamespace(cmd="play", interactive=True, trace=False, host="realm", auth_port=3724,
                               account="sample", password="", char="Aster", invite=None, step=[], script=None,
                               reconnect=0)
        world = Mock(map_id=map_id, pos=(1, 2, 3), logout_refusal=None)
        world.s.fileno.return_value = 5
        world.char_enum.return_value = [{"name": "Aster", "guid": 7, "level": 20, "flags": 0,
                                         "customization_flags": 0, "race": 1, "class": 2, "map": 0,
                                         "zone": 12, "slot": 0}]
        world.player_login.return_value = True
        if isinstance(confirmed, Exception):
            world.logout.side_effect = confirmed
        else:
            world.logout.return_value = confirmed
        with patch.object(cli, "auth_login"), patch.object(cli, "_open_world", return_value=world), \
                patch.object(session, "run_interactive", return_value=code), redirect_stdout(io.StringIO()):
            result = cli._run_client(args)
        self.assertIsNone(cli._PUMP_CLIENT)
        world.leave_bg.assert_not_called()
        world.bg_queue_leave.assert_not_called()
        world.bg_leave.assert_not_called()
        world.pump.assert_called_once_with(3)
        world.s.close.assert_called_once()
        world.logout.assert_called_once()
        event = world.emit.call_args
        self.assertEqual(event.args[0], "session_logout")
        return result, json.loads(event.kwargs["data"])

    def test_login_in_active_battleground_reaches_session_without_leaving_or_waiting_for_transfer(self):
        self.assertEqual(self._exit(True, map_id=529)[0], 0)

    def test_exit_code_requires_both_clean_session_and_confirmed_logout(self):
        self.assertEqual(self._exit(True), (0, {"confirmed": True, "status": "complete"}))
        self.assertEqual(self._exit(True, code=1)[0], 1)
        for failure in (False, ConnectionError("lost")):
            self.assertEqual(self._exit(failure), (1, {"confirmed": False, "status": "unconfirmed"}))

    def test_relog_stops_before_closing_or_authenticating_again(self):
        world = Mock(char_guid=7, char_name="Aster", logout_refusal=2)
        world.logout.return_value = False
        with patch.object(cli, "auth_login") as login, patch.object(cli, "log"):
            with self.assertRaisesRegex(ValueError, "duel_or_freeze"):
                cli.relog_client(world, SimpleNamespace(interactive=True))
            with self.assertRaises(SystemExit) as exc:
                cli.relog_client(world, SimpleNamespace(interactive=False))
            self.assertEqual(exc.exception.code, 3)
            login.assert_not_called()
        world.s.close.assert_not_called()
        event = world.emit.call_args
        self.assertEqual(event.args[0], "relog_result")
        data = json.loads(event.kwargs["data"])
        self.assertEqual(data["status"], "logout_refused")
        self.assertEqual(data["logout"]["reason_code"], 2)
