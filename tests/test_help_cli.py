from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

from wowcli import command_help, help_cli


class OfflineHelpTests(unittest.TestCase):
    def ask(self, *args, expected=0):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(help_cli.run_help(list(args)), expected)
        return output.getvalue()

    def test_module_entry_point_skips_game_configuration(self):
        # Invalid game settings would fail even before an attempted login.
        env = dict(os.environ, MOP_AUTH_PORT="no-login", MOP_WORLD_PORT="no-login")
        result = subprocess.run(
            [sys.executable, "-B", "-m", "wowcli", "help", "battle", "pets", "--json"],
            cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=10,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(json.loads(result.stdout), command_help.lookup(["battle", "pets"]))

    def test_default_topics_and_complete_catalog(self):
        self.assertIn("Battle pets", self.ask())
        self.assertEqual(json.loads(self.ask("--json")), command_help.lookup(["topics"]))
        self.assertEqual(json.loads(self.ask("--all", "--json")), command_help.lookup([]))
        self.assertNotIn("Plugins", json.loads(self.ask("--all", "--json"))["commands"])

    def test_command_usage_guide_and_references(self):
        output = self.ask("jump")
        self.assertIn("jump [forward] [preview=1]", output)
        self.assertIn("docs/travel/movement-forces.md", output)
        self.assertIn("@targettarget", self.ask("@target"))
        for query in (["accept"], ["@tank"], ["repair-item"], ["gear", "set"]):
            with self.subTest(query=query):
                self.assertEqual(json.loads(self.ask(*query, "--json")), command_help.lookup(query))

    def test_miss_and_usage_error_are_distinct(self):
        self.assertIn("glyph-apply", self.ask("glpyh-apply", expected=1))
        result = json.loads(self.ask("glpyh-apply", "--json", expected=1))
        self.assertEqual(result["commands"], {})
        self.assertIn("glyph-apply", result["suggestions"])
        for args in (["--all", "jump"], [""], ["--js"]):
            with self.subTest(args=args), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as cm:
                help_cli.run_help(args)
            self.assertEqual(cm.exception.code, 2)
