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

    def test_every_page_is_reachable_in_order_without_repeats(self):
        first = self.ask("cast")
        self.assertEqual(first["page"], 1)
        self.assertEqual(first["next_page"], 2)
        seen = []
        for number in range(1, first["total_pages"] + 1):
            row = self.ask("cast", f"page={number}")
            self.assertEqual(row["page"], number)
            self.assertEqual(row["page_size"], guide_search.LIMIT)
            self.assertEqual(row["total_sections"], first["total_sections"])
            self.assertEqual(row["guides"], list(dict.fromkeys(s["guide"] for s in row["sections"])))
            seen.extend((s["guide"], s["anchor"]) for s in row["sections"])
        self.assertIsNone(row["next_page"])
        self.assertEqual(len(seen), first["total_sections"])
        self.assertEqual(len(set(seen)), len(seen))
        self.assertNotIn("page", self.ask())

    def test_quoted_search_and_page_validation(self):
        row = self.ask('"Dalaran', 'well"', 'page=1')
        self.assertEqual(row["sections"], self.ask("Dalaran", "well")["sections"])
        for args in (("page=1",), ("cast", "page=0"), ("cast", "page=-1"),
                     ("cast", "page=1.5"), ("cast", "page=1", "page=1"), ("page=2", "cast")):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "page"):
                self.ask(*args)

    def test_offline_pagination_hint_and_past_last_page(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(help_cli.run_help(["docs", "cast"]), 0)
        self.assertIn("page=2", output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(help_cli.run_help(["docs", "cast", "page=2", "--json"]), 0)
        self.assertEqual(json.loads(output.getvalue()), self.ask("cast", "page=2"))
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(help_cli.run_help(["docs", "cast", "page=9999"]), 1)
        self.assertIn("No page 9999", output.getvalue())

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
