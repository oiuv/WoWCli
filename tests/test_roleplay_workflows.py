import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, PropertyMock, patch

from wowcli.gameplay import quest_region, story_journal
from wowcli.gameplay.pets import presets


class RoleplayWorkflowTests(unittest.TestCase):
    def test_region_reports_missing_map_data_as_a_command_error(self):
        catalog = Mock()
        type(catalog).zone_maps = PropertyMock(side_effect=FileNotFoundError("WorldMapArea.dbc"))
        world = SimpleNamespace(client_catalog=catalog, map_id=0, play=SimpleNamespace(me=Mock()))
        with self.assertRaisesRegex(ValueError, "WorldMapArea.dbc.*WOWCLI_DATA"):
            quest_region.report(world, None, None, ["12"])

    def test_region_never_uses_adjacent_chart_markers(self):
        world = SimpleNamespace(map_id=0, pos=(0, 0, 0),
                                play=SimpleNamespace(quest_status=lambda _: "complete"))
        chart = {"id": 12, "map_id": 0, "chart_ids": [30]}
        with patch.object(quest_region, "quest_objectives", return_value=[]):
            unrelated = [{"map": 0, "area": 39, "objective_index": -1, "blob": 5}]
            self.assertIsNone(quest_region._eligible(world, 62, {}, {}, unrelated, chart))
            row = quest_region._eligible(world, 62, {}, {"zone_or_sort": 12}, unrelated, chart)
        self.assertEqual(row["matched_by"], "quest_zone")
        self.assertEqual(row["markers"], [])

    def test_story_reopens_and_pages_without_leaking_other_characters(self):
        world = SimpleNamespace(char_guid=108, map_id=0, zone_id=12, emit=Mock())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "story.sqlite"
            with closing(story_journal.StoryJournal(path, "localhost", 3724, 8085, None)) as journal:
                journal.observe(world, "npc_speech", {"text": "L'Étoile"})
                journal.observe(world, "quest_offer", {"quest": 62, "title": "Fargodeep"})
                world.char_guid = 109
                journal.observe(world, "npc_speech", {"text": "Other character"})
            with closing(story_journal.StoryJournal(path, "LOCALHOST", 3724, 8085, None)) as journal:
                first = journal.recent(108, {"limit": 1})
                self.assertEqual(first["entries"][0]["quest_id"], 62)
                self.assertEqual(first["next_before"], first["entries"][0]["id"])
                previous = journal.recent(108, {"before": first["next_before"], "text": "étoile"})
                self.assertEqual(len(previous["entries"]), 1)
                self.assertIsNone(previous["next_before"])
            with closing(story_journal.StoryJournal(path, "localhost", 3724, 8087, None)) as journal:
                self.assertEqual(journal.recent(108, {})["entries"], [])

    def test_story_preserves_only_confirmed_quest_claims(self):
        world = SimpleNamespace(char_guid=108, map_id=0, zone_id=12, emit=Mock())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "story.sqlite"
            with closing(story_journal.StoryJournal(path, "localhost", 3724, 8085, None)) as journal:
                world.story_journal = journal
                for status in ("rejected", "unconfirmed", "rewarded"):
                    story_journal.emit_story(world, "quest_claim", {"quest": 62, "status": status})
            with closing(story_journal.StoryJournal(path, "localhost", 3724, 8085, None)) as journal:
                entries = journal.recent(108, {"kind": "quest", "quest": 62})["entries"]
        self.assertEqual(world.emit.call_count, 3)
        self.assertEqual([row["data"]["status"] for row in entries], ["rewarded"])

    def test_story_records_gossip_text_and_ignores_unconfirmed_windows(self):
        world = SimpleNamespace(char_guid=108, map_id=0, zone_id=12, emit=Mock())
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "story.sqlite"
            with closing(story_journal.StoryJournal(path, "localhost", 3724, 8085, None)) as journal:
                journal.observe(world, "gossip_choose", {"status": "unconfirmed"})
                journal.observe(world, "gossip_open", {"menu": {"greeting": [{"variants": []}]}})
                greeting = [{"source": "realm", "variants": ["Whaddya want?"]}]
                journal.observe(world, "gossip_open", {"menu": {"guid": "42", "greeting": greeting}})
                entries = journal.recent(108, {"kind": "dialogue", "text": "whaddya"})["entries"]
                self.assertEqual(len(journal.recent(108, {"kind": "dialogue"})["entries"]), 1)
        self.assertEqual([row["data"]["menu"]["guid"] for row in entries], ["42"])

    def test_missing_pet_prevents_all_slot_changes(self):
        world = SimpleNamespace()
        planned = {"name": "Solo", "slots": {
            "1": {"pet_id": "42", "species": 75, "abilities": {}},
            "2": {"pet_id": "99", "species": 70, "abilities": {}},
        }}
        world.client_catalog = SimpleNamespace(battle_pet_species_flags={})
        pets = [{"pet_id": 42, "species": 75, "health": 1000}]
        slots = [{"slot": index, "pet_id": 0, "unlocked": True} for index in (1, 2)]
        with (
            patch.object(presets.journal, "require_editable"),
            patch.object(presets.journal, "read", return_value=(pets, slots)),
            patch.object(presets.collection, "abilities", return_value=[]),
            patch.object(presets.journal, "_equip") as equip,
        ):
            result = presets._apply(world, None, None, None, planned, True)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(result["slots"][1]["status"], "pet_unavailable")
        equip.assert_not_called()


if __name__ == "__main__":
    unittest.main()
