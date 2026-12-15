import json
import re
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli, command_help, session
from wowcli.plugins import runtime


class CommandHelpTests(unittest.TestCase):
    def ask(self, query="", plugins=None):
        world = SimpleNamespace(plugins=plugins, emit=Mock())
        cli.run_verb(world, None, "help " + query, strict=True)
        self.assertEqual(world.emit.call_args.args, ("command_help",))
        return json.loads(world.emit.call_args.kwargs["data"])

    def test_full_help_and_topics_use_the_same_catalog(self):
        full = self.ask()
        self.assertEqual(full, {"commands": session.COMMAND_HELP})
        self.assertNotIn("Plugins", full["commands"])
        topics = self.ask("topics")
        self.assertEqual(topics["topics"], {topic: len(rows) for topic, rows in full["commands"].items()})
        self.assertEqual(topics["commands"], {})
        self.assertEqual(topics["guides"], ["docs/README.md"])

    def test_exact_verbs_keep_all_signatures_and_hide_substrings(self):
        self.assertEqual(self.ask("STATE")["commands"], {"Session": ["state"]})
        self.assertEqual(len(self.ask("repair-item")["commands"]["Equipment"]), 2)
        self.assertEqual(set(self.ask("accept")["commands"]), {"Group", "Quests"})
        result = self.ask("spec-switch")
        self.assertEqual(result["guides"], ["docs/gameplay/talents.md"])
        self.assertEqual(len(result["commands"]["Character"]), 1)

    def test_topics_keywords_multiple_words_and_suggestions(self):
        self.assertEqual(self.ask('"battle pets"')["commands"]["Battle pets"], session.COMMAND_HELP["Battle pets"])
        matches = self.ask("gear set")
        self.assertEqual(matches["guides"], ["docs/items/equipment.md"])
        self.assertTrue(any(row.startswith("gear-set-use ") for row in matches["commands"]["Equipment"]))
        result = self.ask("glpyh-apply")
        self.assertEqual(result["commands"], {})
        self.assertIn("glyph-apply", result["suggestions"])
        with self.assertRaisesRegex(ValueError, "usage"):
            self.ask('""')

    def test_plugin_lookups_are_scoped_to_the_current_session(self):
        host = runtime.load(["plugins_local.examples.character_preview"])
        self.assertEqual(self.ask("character-preview", host)["commands"],
                         {"Plugins": ["plugin character-preview level"]})
        self.assertEqual(self.ask("plugin character-preview", host)["guides"], ["docs/client/plugins.md"])
        self.assertIn("Plugins", self.ask("topics", host)["topics"])
        self.assertEqual(self.ask("character-preview")["commands"], {})

    def test_all_registered_gameplay_commands_are_discoverable(self):
        names = {row.split()[0] for rows in session.COMMAND_HELP.values() for row in rows}
        registered = set(cli.PLAY_VERBS)
        for module in vars(cli).values():
            if getattr(module, "__name__", "").startswith("wowcli.gameplay."):
                registered.update(getattr(module, "COMMANDS", ()))
        self.assertEqual(registered - names, set())
        self.assertEqual(self.ask("pet-battle-catch")["guides"], ["docs/pets/wild-pet-battle.md"])
        self.assertNotIn("Social", self.ask("spec")["commands"])
        self.assertNotIn("enchant-preview", self.ask("character-preview")["suggestions"])

    def test_specific_help_points_to_the_action_guide(self):
        self.assertEqual(self.ask("wait-for")["guides"], ["docs/client/waiting.md"])
        self.assertEqual(self.ask("pet-heal")["guides"], ["docs/pets/wild-pet-battle.md"])
        self.assertEqual(self.ask("heal")["guides"], ["docs/gameplay/healing.md"])
        self.assertEqual(self.ask("heals")["guides"], ["docs/gameplay/healing.md"])
        self.assertEqual(self.ask("healthstone")["guides"], ["docs/gameplay/healthstone.md"])
        self.assertEqual(self.ask("bg-resurrect")["guides"], ["docs/gameplay/death-recovery.md"])

    def test_group_and_instance_commands_link_to_their_workflows(self):
        for verb in ("target-state", "assist", "focus", "group-combat", "group-member", "follow-member"):
            self.assertEqual(self.ask(verb)["guides"], ["docs/gameplay/group-combat.md"])
        for verb in ("dungeon-difficulty", "raid-difficulty", "instance-lockouts", "instance-lock-response",
                     "instance-reset", "instance-reset-time", "instance-exit-warning"):
            self.assertEqual(self.ask(verb)["guides"], ["docs/instances/lockouts.md"])
        self.assertEqual(self.ask("group-state")["guides"], ["docs/gameplay/group.md"])

    def test_combat_commands_link_to_their_workflows(self):
        groups = {
            "combat-state": ("attack-confirm", "auto-repeat-stop", "threat", "combat-log"),
            "gameplay/character-sheet": ("character-stats", "spellbook", "action-set", "experience", "server-time"),
            "gameplay/spell-costs": ("combo-points", "cooldowns", "runes", "spell-cost", "spell-charges"),
            "gameplay/casting": ("cast", "cast-confirm", "nearby-casts", "cast-stop", "interrupts", "face-target"),
            "gameplay/automatic-combat": ("kill", "rest"),
        }
        for guide, verbs in groups.items():
            for verb in verbs:
                with self.subTest(verb=verb):
                    self.assertEqual(self.ask(verb)["guides"], [f"docs/{guide}.md"])

    def test_quest_commands_link_to_their_workflows(self):
        for verb in ("quest-from-item", "quest-item", "quest-use", "object-read", "collect"):
            self.assertEqual(self.ask(verb)["guides"], ["docs/gameplay/quest-items.md"])
        for verb in ("quest-track", "quest-share-accept", "wait-quest", "quest-choice", "scene"):
            self.assertEqual(self.ask(verb)["guides"], ["docs/gameplay/quest-progress.md"])
        self.assertEqual(self.ask("quest-list")["guides"], ["docs/quest-discovery.md"])

    def test_travel_commands_link_directly_to_the_right_instances(self):
        for verb in ("gate-signal", "raigonn", "culling-crates", "violet-hold"):
            self.assertEqual(self.ask(verb)["guides"], ["docs/instances/dungeon-travel.md"])
        self.assertEqual(self.ask("jikun-wings")["guides"], ["docs/instances/raid-travel.md"])

    def test_pvp_help_separates_queues_from_in_match_actions(self):
        actions = {
            "instances/battlegrounds": ("bg-join", "arena-join", "pvp-record"),
            "gameplay/pvp": ("pvp-status", "pvp-flag", "pvp-honor"),
            "instances/battleground-objectives": ("pvp-capture", "pvp-ctf", "pvp-supplies",
                                                "pvp-orb", "pvp-cart", "pvp-switch", "pvp-relic",
                                                "pvp-gunship", "pvp-seaforium", "pvp-siege"),
            "instances/arenas": ("pvp-sight",),
            "gameplay/outdoor-pvp": ("pvp-halaa", "battlefield-leave"),
        }
        for guide, verbs in actions.items():
            for verb in verbs:
                with self.subTest(verb=verb):
                    self.assertEqual(self.ask(verb)["guides"], [f"docs/{guide}.md"])

    def test_boss_commands_open_their_encounter_guides(self):
        bosses = {
            "dungeon-bosses": "vojak pavalak baine murozond",
            "mogushan-vaults": "feng garajal spirit-kings elegon emperor",
            "heart-of-fear": "tayak garalon meljarak unsok shekzeer",
            "raid-bosses": "tortos immerseus halion kalecgos",
        }
        for guide, verbs in bosses.items():
            for verb in verbs.split():
                with self.subTest(verb=verb):
                    self.assertEqual(self.ask(verb)["guides"], [f"docs/instances/{guide}.md"])

    def test_all_command_guides_mention_the_verb(self):
        root = Path(__file__).resolve().parents[1]
        words = {}
        for topic, rows in session.COMMAND_HELP.items():
            for row in rows:
                path = command_help.guide(topic, row)
                if path not in words:
                    text = (root / path).read_text(encoding="utf-8")
                    words[path] = set(re.findall(r"[\w-]+", text))
                verb = row.split()[0]
                self.assertTrue(verb in words[path], (topic, row, path))
