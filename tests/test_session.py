import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from wowcli.cli import PlayState, TrackedObject, UF_PLAYER_COINAGE, UF_PLAYER_NEXT_XP, UF_PLAYER_XP, run_verb

from wowcli import session
from wowcli.plugins import Plugin, PluginCommand
from wowcli.plugins.runtime import PluginHost
from wowcli.session import EventLog, _command


class SessionCommandTests(unittest.TestCase):
    def test_json_commands_keep_request_ids_and_reject_multiple_lines(self):
        self.assertEqual(_command('{"id":"turn","command":"  state  "}', 5), ("turn", "state"))
        with self.assertRaises(ValueError):
            _command(r'{"command":"state\nexit"}', 5)


    def test_wait_pumps_world_and_rejects_unbounded_input(self):
        world = Mock()
        run_verb(world, None, "wait 1.25", strict=True)
        world.pump.assert_called_once_with(1.25)
        with self.assertRaisesRegex(ValueError, "finite"):
            run_verb(world, None, "wait infinity", strict=True)

    def test_unknown_interactive_command_reports_error(self):
        with self.assertRaisesRegex(ValueError, "unknown command"):
            run_verb(Mock(), None, "unknown-test-command", strict=True)


    def test_cast_and_path_require_positional_arguments(self):
        for verb in ("cast", "goto-path"):
            with self.subTest(verb=verb), self.assertRaisesRegex(ValueError, "usage: " + verb):
                run_verb(Mock(), None, verb, strict=True)


    def test_use_item_resolves_current_backpack_slot_to_item_guid(self):
        world = Mock()
        item_guid = 4611686018427387999
        world.play.inventory.return_value = [(255, 24, item_guid, 5656, 1)]
        run_verb(world, None, "use-item 255 24", strict=True)
        world.use_item.assert_called_once_with(255, 24, item_guid)
        with self.assertRaisesRegex(ValueError, "no valid item GUID"):
            run_verb(world, None, "use-item 255 25", strict=True)


    def test_event_log_preserves_nested_fields_and_omits_account(self):
        stream = io.StringIO()
        EventLog(stream).write("quest_credit", {"data": '{"count":1}', "account": "player"})
        item = json.loads(stream.getvalue())
        self.assertEqual(item["event"], "quest_credit")
        self.assertEqual(item["fields"], {"data": {"count": 1}})
        self.assertGreaterEqual(item["time_ms"], 0)


    def test_state_reads_experience_and_64_bit_money(self):
        me = TrackedObject(guid=55, typeid=4)
        me.fields.update({UF_PLAYER_XP: 345, UF_PLAYER_NEXT_XP: 2200,
                          UF_PLAYER_COINAGE: 17, UF_PLAYER_COINAGE + 1: 1})
        world = SimpleNamespace(char_name="Tester", char_guid=55, map_id=0, pos=(1, 2, 3), orientation=1., emit=Mock())
        world.npc_services = SimpleNamespace(awaiting_taxi_spline=lambda: False)
        world.play = PlayState(world)
        world.play.objs[55] = me
        run_verb(world, None, "state", strict=True)
        payload = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(payload["experience"], {"current": 345, "next_level_at": 2200})
        self.assertEqual(payload["money_copper"], (1 << 32) + 17)
        self.assertEqual(payload["orientation"], 1.)
        self.assertEqual(payload["runback_speed_yards_per_second"], 4.5)


class InteractiveRecoveryTests(unittest.TestCase):
    def test_step_stop_preserves_exit_code_and_only_enriches_its_own_result(self):
        world = SimpleNamespace(char_guid=71, map_id=0, pos=(1, 2, 3), emit=Mock(), pump=Mock(), move_stop=Mock())
        play = PlayState(world)
        play.quest_state_str = Mock(return_value="42:incomplete")
        with patch("wowcli.cli.log"), self.assertRaises(SystemExit) as stopped:
            play.stuck("wait-quest", ["42", "unused"], "objective-timeout", 42)
        self.assertEqual(stopped.exception.code, 3)
        world.move_stop.assert_called_once_with()
        commands = io.StringIO('{"id":"q","command":"wait-quest 42 complete"}\ninvalid\nplain\nstate\nexit\n')
        dispatch = Mock(side_effect=[stopped.exception, ValueError("bad command"), SystemExit(3), None])
        self.assertEqual(session.run_interactive(world, dispatch, commands), 0)
        rows = [json.loads(item.kwargs["data"]) for item in world.emit.call_args_list
                if item.args == ("command_result",)]
        self.assertEqual(rows[0], {"id": "q", "status": "error", "error": "3", "exit_code": 3,
                                   "verb": "wait-quest", "reason": "objective-timeout",
                                   "map": 0, "position": [1, 2, 3], "quest": 42})
        self.assertEqual(rows[1]["error"], "bad command")
        self.assertEqual(rows[2]["error"], "3")
        self.assertEqual(rows[3]["status"], "dispatched")
        self.assertTrue(all("reason" not in row for row in rows[1:]))

    def test_world_loss_marks_command_uncertain_and_discards_old_input(self):
        old = SimpleNamespace(char_guid=71, s=Mock(), pump=Mock(), emit=Mock())
        new = SimpleNamespace(char_guid=71, char_name="Tester", map_id=1, pump=Mock())
        commands = []

        def dispatch(world, command):
            commands.append((world, command))
            if world is old:
                raise ConnectionResetError("link lost")

        def reader(*, target, args, daemon):
            _, pending, generation = args

            def submit(request_id, command):
                pending.put((request_id, command, None, generation()))

            def emit(event, *, data):
                events.append((event, json.loads(data)))
                if event == "session_reconnected":
                    submit("too-soon", "item-split")
                    submit("resume", "resume")
                if event == "session_resumed":
                    submit("state", "state")
                    submit("quit", "exit")

            def start():
                submit("split", "item-split")
                submit("buffered", "item-move")

            new.emit = emit
            old.emit = emit
            return SimpleNamespace(start=start)

        events = []
        reopen = Mock(return_value=new)
        with patch.object(session.threading, "Thread", side_effect=reader), patch.object(session.time, "sleep"):
            self.assertEqual(session.run_interactive(old, dispatch, None, reconnect=reopen, attempts=2), 0)
        self.assertEqual(commands, [(old, "item-split"), (new, "state")])
        reopen.assert_called_once_with(old, 71)
        old.s.close.assert_called_once()
        results = {data["id"]: data["status"] for event, data in events if event == "command_result"}
        self.assertEqual(results, {"split": "unconfirmed", "buffered": "not_dispatched",
                                   "too-soon": "not_dispatched", "resume": "dispatched",
                                   "state": "dispatched", "quit": "dispatched"})

    def test_idle_world_loss_retries_only_for_the_configured_budget(self):
        world = SimpleNamespace(char_guid=71, s=Mock(), emit=Mock(),
                                pump=Mock(side_effect=ConnectionError("link lost")))
        reopen = Mock(side_effect=ConnectionRefusedError("realm unavailable"))
        with patch.object(session.threading, "Thread"), patch.object(session.time, "sleep") as wait:
            self.assertEqual(session.run_interactive(world, Mock(), None, reconnect=reopen, attempts=3), 1)
        self.assertEqual(reopen.call_args_list, [call(world, 71)] * 3)
        self.assertEqual(wait.call_args_list, [call(1), call(2), call(4)])
        self.assertEqual(world.emit.call_args.args, ("session_end",))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]),
                         {"status": "connection_lost", "error": "realm unavailable"})

    def test_plugin_cannot_continue_world_actions_after_a_connection_loss(self):
        def handler(context, args):
            for _ in range(2):
                try:
                    context.run("item-split")
                except ConnectionError:
                    pass
            return {}

        plugin = Plugin("sample", {"split": PluginCommand("split", handler)})
        dispatch = Mock(side_effect=ConnectionError("link lost"))
        world = SimpleNamespace(emit=Mock())
        with self.assertRaisesRegex(ConnectionError, "link lost"):
            PluginHost([plugin]).execute(world, ["sample", "split"], dispatch)
        dispatch.assert_called_once_with("item-split")
        world.emit.assert_not_called()
