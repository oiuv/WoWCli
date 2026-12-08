import io
import json
import unittest
from unittest.mock import Mock

from wowcli.cli import run_verb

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


    def test_event_log_preserves_nested_fields_and_omits_account(self):
        stream = io.StringIO()
        EventLog(stream).write("quest_credit", {"data": '{"count":1}', "account": "player"})
        item = json.loads(stream.getvalue())
        self.assertEqual(item["event"], "quest_credit")
        self.assertEqual(item["fields"], {"data": {"count": 1}})
        self.assertGreaterEqual(item["time_ms"], 0)
