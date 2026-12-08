import io
import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import TrackedObject, UF_PLAYER_COINAGE, UF_PLAYER_NEXT_XP, UF_PLAYER_XP, run_verb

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
        play = SimpleNamespace(me=lambda: me, known_spells=set(), quest_log=lambda: [],
                               is_dead=lambda: False, is_ghost=lambda: False, on_taxi=lambda: False,
                               run_speed=lambda: 7.0)
        world = SimpleNamespace(play=play, char_name="Tester", char_guid=55, map_id=0, pos=(1, 2, 3), emit=Mock())
        run_verb(world, None, "state", strict=True)
        payload = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(payload["experience"], {"current": 345, "next_level_at": 2200})
        self.assertEqual(payload["money_copper"], (1 << 32) + 17)
