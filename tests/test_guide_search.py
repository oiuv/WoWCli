from contextlib import redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from wowcli import command_help, guide_search, help_cli


class GuideSearchTests(unittest.TestCase):
    def ask(self, *words):
        return command_help.lookup(["docs", *words])

    def test_index_and_specific_heading(self):
        contents = self.ask()
        self.assertEqual(contents["guides"], ["docs/README.md"])
        self.assertIn("travel", [row["anchor"] for row in contents["sections"]])
        result = self.ask("DaLARAN", "well")
        first = result["sections"][0]
        self.assertEqual((first["guide"], first["anchor"]), ("docs/travel.md", "dalaran-well"))
        page = (guide_search.ROOT / first["guide"]).read_text(encoding="utf-8")
        self.assertEqual(page.splitlines()[first["line"] - 1], "## Dalaran well")
        self.assertTrue(any(s["anchor"] == "dalaran-well" for s in self.ask("5273")["sections"]))

    def test_commands_and_bounded_results(self):
        row = self.ask("jump", "forward")["sections"][0]
        self.assertEqual(row["guide"], "docs/travel/movement-forces.md")
        self.assertIn("jump forward", row["excerpt"])
        broad = self.ask("cast")
        self.assertGreater(broad["total_sections"], guide_search.LIMIT)
        self.assertEqual(len(broad["sections"]), guide_search.LIMIT)
        self.assertEqual(self.ask(".*")["sections"], [])

    def test_fences_duplicate_headings_and_links(self):
        lines = ["# Test", "~~~", "## comment", "~~~", "## [Go](a.md) `here`", "text",
                 "```text", "# example", "```", "## Go here"]
        headings = list(guide_search.sections(lines))
        self.assertEqual([(slug, number) for _, slug, number, _ in headings],
                         [("test", 1), ("go-here", 5), ("go-here-1", 10)])
        self.assertIn("# example", headings[1][3])

    def test_missing_files_leave_catalog_queries_available(self):
        with patch.object(guide_search, "ROOT", guide_search.ROOT / "missing-guides"):
            self.assertEqual(self.ask("jump")["sections"], [])
            self.assertTrue(command_help.lookup(["jump"])["commands"])

    def test_offline_text_and_json_share_session_results(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(help_cli.run_help(["docs", "jump"]), 0)
        self.assertIn("docs/travel/movement-forces.md#jump-on-foot", output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(help_cli.run_help(["docs", "jump", "--json"]), 0)
        self.assertEqual(json.loads(output.getvalue()), self.ask("jump"))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(help_cli.run_help(["docs", "nosuchheading527312345"]), 1)
        self.assertIn("No matching guide section", output.getvalue())
