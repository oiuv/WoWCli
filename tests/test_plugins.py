import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.cli import run_verb
from wowcli.plugins import Plugin, PluginCommand, runtime
from wowcli.session import emit_data


def make_world(host):
    world = SimpleNamespace(plugins=host, recorded=[])

    def emit(event, **fields):
        world.recorded.append((event, json.loads(fields["data"])))
        if host:
            host.receive(world, event, fields)

    world.emit = emit
    return world


class PluginTests(unittest.TestCase):
    def test_default_dispatch_imports_no_optional_modules(self):
        with patch.object(runtime, "import_module") as importer:
            host = runtime.load([])
        importer.assert_not_called()
        world = make_world(host)

        run_verb(world, None, "plugins", strict=True)
        self.assertEqual(world.recorded, [("plugin_list", {"api_version": 1, "enabled": []})])
        with self.assertRaisesRegex(ValueError, "no plugins enabled"):
            run_verb(world, None, "plugin quest-tracker summary", strict=True)

    def test_personal_example_reads_only_the_character_summary(self):
        host = runtime.load(["plugins_local.examples.character_preview"])
        world = make_world(host)

        def dispatch(command):
            self.assertEqual(command, "state")
            emit_data(world, "other_event", {"level": 1})
            emit_data(world, "player_state", {"character": "Neryth", "level": 90, "map": 0})

        host.execute(world, ["character-preview", "level"], dispatch)
        self.assertEqual(world.recorded[-1], ("plugin_result", {
            "plugin": "character-preview", "command": "level", "result": {"character": "Neryth", "level": 90},
        }))
        with self.assertRaisesRegex(ValueError, "usage: plugin character-preview level"):
            host.execute(world, ["character-preview", "level", "extra"], dispatch)
        with self.assertRaisesRegex(ValueError, "no player_state"):
            host.execute(world, ["character-preview", "level"], lambda _: None)

    def test_duplicate_plugin_name_is_rejected_across_module_aliases(self):
        with self.assertRaisesRegex(ValueError, "duplicate plugin name"):
            runtime.load(["quest-tracker", "wowcli.plugins.quest_tracker"])

    def test_tracker_combines_a_core_journal_reply_with_recent_credit(self):
        host = runtime.load(["quest-tracker"])
        world = make_world(host)
        active = {"quest": 60, "title": "Kobold Candles", "status": "incomplete"}
        credit = {"quest": 60, "object": 772, "type": 1, "count": 3, "required": 8}

        def journal(_, args):
            self.assertEqual(args, ["60"])
            emit_data(world, "quest_journal", {"quests": [active]})

        world.quest_progress = SimpleNamespace(journal=journal)
        emit_data(world, "quest_credit", credit)
        run_verb(world, None, "plugin quest-tracker summary 60", strict=True)
        self.assertEqual(world.recorded[-1], ("plugin_result", {
            "plugin": "quest-tracker", "command": "summary",
            "result": {"quests": [dict(active, recent_credit=[credit])]},
        }))

        emit_data(world, "quest_abandon_result", {"quest": 60, "status": "abandoned"})
        run_verb(world, None, "plugin quest-tracker summary 60", strict=True)
        self.assertEqual(world.recorded[-1][1]["result"]["quests"][0]["recent_credit"], [])

        emit_data(world, "quest_credit", credit)
        emit_data(world, "character_left", {"name": "First", "guid": "17"})
        run_verb(world, None, "plugin quest-tracker summary 60", strict=True)
        self.assertEqual(world.recorded[-1][1]["result"]["quests"][0]["recent_credit"], [])

    def test_failing_observer_is_isolated_from_other_observers(self):
        observed = []

        def broken(_, fields):
            fields["data"]["count"] = 100
            raise RuntimeError("observer failed")

        first = Plugin("broken", {}, frozenset({"quest_credit"}), broken)
        second = Plugin("working", {}, frozenset({"quest_credit"}), lambda _, fields: observed.append(fields))
        world = make_world(runtime.PluginHost([first, second]))
        emit_data(world, "quest_credit", {"count": 2})
        emit_data(world, "quest_credit", {"count": 3})

        self.assertEqual(observed, [{"data": {"count": 2}}, {"data": {"count": 3}}])
        diagnostics = [row for event, row in world.recorded if event == "plugin_error"]
        self.assertEqual(diagnostics, [{"plugin": "broken", "phase": "observation", "error": "observer failed"}])

    def test_context_prevents_recursive_and_late_dispatch(self):
        captured = []

        def actions(context, _):
            captured.append(context)
            with self.assertRaisesRegex(ValueError, "built-in gameplay command"):
                context.run("plugin example actions")
            return {}

        example = Plugin("example", {"actions": PluginCommand("plugin example actions", actions)})
        world = make_world(runtime.PluginHost([example]))
        run_verb(world, None, "plugin example actions", strict=True)
        with self.assertRaisesRegex(ValueError, "inside a plugin command"):
            captured[0].run("state")
