from contextlib import redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from wowcli import command_help, guide_search, help_cli


class GuideSearchTests(unittest.TestCase):
    def ask(self, *words):
        return command_help.lookup(["docs", *words])

    def test_topic_index_opens_pet_and_profession_guides(self):
        sections = self.ask()["sections"]
        for anchor, path in (("pets", "pets/wild-pet-battle.md"), ("professions", "professions/README.md")):
            position = next(i for i, row in enumerate(sections, 1) if row["anchor"] == anchor)
            row, = self.ask(f"show={position}")["sections"]
            self.assertIn(path, row["markdown"])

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

    def test_boss_search_opens_the_mechanic_instead_of_the_link_table(self):
        for query, guide in (("Tortos shell kicks", "raid-bosses"),
                             ("Echo of Baine", "dungeon-bosses"),
                             ("Spirit Kings party rescues", "mogushan-vaults"),
                             ("Garalon's Pheromones", "heart-of-fear")):
            with self.subTest(query=query):
                row, = self.ask(query, "show=1")["sections"]
                self.assertEqual(row["guide"], f"docs/instances/{guide}.md")
                self.assertIn("```text", row["markdown"])

    def test_travel_topics_open_the_full_route_and_keep_links_out_of_excerpts(self):
        for title, guide in (("Molten Core window", "instances/raid-travel"),
                             ("Raigonn artillery", "instances/dungeon-travel"),
                             ("Dalaran teleport crystals", "travel/world-portals"),
                             ("Deeprun Tram", "travel/transport-quests")):
            with self.subTest(title=title):
                rows = self.ask(title)["sections"]
                self.assertEqual(rows[0]["guide"], f"docs/{guide}.md")
                self.assertFalse(any("<a name=" in row.get("excerpt", "") for row in rows))
                detail, = self.ask(title, "show=1")["sections"]
                self.assertGreater(len(detail["markdown"].splitlines()), 7)

    def test_find_a_heading_by_words_with_gaps_or_in_reverse_order(self):
        for tokens in (("stance", "stealth"), ("STEALTH", "stance")):
            row, = self.ask(*tokens, "show=1")["sections"]
            self.assertEqual(row["guide"], "docs/gameplay/spell-info.md")
            self.assertEqual(row["anchor"], "check-stance-and-stealth")
            self.assertNotIn("excerpt", row)
            self.assertIn("cast-confirm 1784", row["markdown"])
        self.assertEqual(self.ask("steal", "stance")["sections"], [])

    def test_heading_keywords_rank_after_literal_titles_and_before_prose(self):
        lines = ["# Cast a spell", "# Cast spell safely", "# Cast spell", "# Notes",
                 "cast spell", "# Other", "Cast a different spell", "# ID 1 or 2"]
        with patch.object(guide_search.Path, "rglob", return_value=[]), \
                patch.object(guide_search.Path, "read_text", side_effect=["\n".join(lines), "", ""] * 2):
            matches = self.ask("cast", "spell")["sections"]
            self.assertEqual([row["title"] for row in matches],
                             ["Cast spell", "Cast spell safely", "Cast a spell", "Notes"])
            self.assertEqual(matches[3]["excerpt"], "cast spell")
            self.assertEqual(self.ask("1", "2")["sections"], [])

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

    def test_show_one_guide_section_with_code_and_without_the_next_heading(self):
        page = self.ask("Dalaran", "well")
        self.assertNotIn("markdown", page["sections"][0])
        result = self.ask('"Dalaran', 'well"', "show=1")
        section, = result["sections"]
        markdown = section.pop("markdown")
        self.assertEqual(section, page["sections"][0])
        self.assertEqual(result["total_sections"], page["total_sections"])
        self.assertTrue(markdown.startswith("## Dalaran well\n"))
        self.assertIn("```text\ntravel-route 571 5794,562,629.3", markdown)
        self.assertNotIn("\n## ", markdown)
        self.assertEqual(result["show"], 1)

    def test_show_number_is_relative_to_page_and_works_in_the_index(self):
        second = self.ask("cast", "page=2")
        picked = self.ask("cast", "page=2", "show=3")
        alternate = self.ask("cast", "SHOW=3", "page=2")
        self.assertEqual(alternate["query"], "docs cast SHOW=3 page=2")
        self.assertEqual(picked["sections"], alternate["sections"])
        item, = picked["sections"]
        self.assertIn(item["title"], item.pop("markdown").splitlines()[0])
        self.assertEqual(item, second["sections"][2])
        self.assertEqual(picked["guides"], [item["guide"]])
        categories = self.ask()["sections"]
        num = next(i for i, row in enumerate(categories, 1) if row["anchor"] == "travel")
        row, = self.ask(f"show={num}")["sections"]
        self.assertIn("travel/locations.md", row["markdown"])
        self.assertNotIn("## Gameplay", row["markdown"])

    def test_show_validation_and_empty_search(self):
        for args in (("show=0",), ("show=-1",), ("show=1.5",), ("show=2", "cast"),
                     ("cast", "show=1", "show=2"), ("cast", "show=11"), ("show=999",)):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, "show"):
                self.ask(*args)
        self.assertEqual(self.ask("cast", "page=99999", "show=1")["sections"], [])
        self.assertEqual(self.ask("nosuchheading527312345", "show=1")["sections"], [])

    def test_show_text_and_json_preserve_markdown_and_unicode(self):
        args = ["docs", "运行示例", "show=1"]
        expected = self.ask(*args[1:])
        markdown = expected["sections"][0]["markdown"]
        self.assertIn("plugin character-preview level", markdown)
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(help_cli.run_help(args), 0)
        self.assertIn(markdown, output.getvalue())
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(help_cli.run_help([*args, "--json"]), 0)
        self.assertEqual(json.loads(output.getvalue()), expected)
        self.assertEqual(len(output.getvalue().splitlines()), 1)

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
