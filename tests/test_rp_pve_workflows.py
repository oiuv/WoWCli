from contextlib import closing
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli import encounter_data
from wowcli.client_data import ClientCatalog
from wowcli.gameplay import instance_attempts, instance_preflight, transmog_profiles


class TransmogProfilesTests(unittest.TestCase):
    def test_saved_profiles_survive_reopen_and_remain_character_scoped(self):
        slots = {"chest": "500", "legs": "original"}
        with TemporaryDirectory() as folder:
            path = Path(folder) / "looks.sqlite"
            with closing(transmog_profiles._open(path)) as db:
                self.assertEqual(transmog_profiles._access(db, "one", "save", "City", slots)["status"], "saved")
                duplicate = transmog_profiles._access(db, "one", "save", "city", {"head": "700"})
                self.assertEqual(duplicate["status"], "already_exists")
            with closing(transmog_profiles._open(path)) as db:
                self.assertEqual(transmog_profiles._access(db, "one", "show", "city")["slots"], slots)
                self.assertEqual(transmog_profiles._access(db, "two", "list", None)["profiles"], [])
                self.assertEqual(transmog_profiles._access(db, "two", "delete", "City")["status"], "not_found")


class InstancePreflightTests(unittest.TestCase):
    def test_reports_confirmed_bot_and_unknown_role_without_changing_state(self):
        members = [
            {"guid": "1", "name": "Guide", "online": True, "role_names": ["tank"]},
            {"guid": "2", "name": "Bot", "online": True, "role_names": []},
        ]
        group = {"members": members}
        world = SimpleNamespace(
            play=SimpleNamespace(me=lambda: object()),
            client_catalog=SimpleNamespace(lookup=lambda kind, entry: {"instance_type": 1, "name": "Stockade"},
                                           travel_portals=[object()], encounter_credit_index=None),
            instance_lockouts=SimpleNamespace(query=Mock(return_value={"status": "confirmed", "lockouts": []})),
            party=SimpleNamespace(group=group, snapshot=lambda: {"group": group, "ready_check": None}),
        )
        with (patch.object(instance_preflight.consumables, "list_items", return_value={"items": []}),
              patch.object(instance_preflight.playerbots, "roster_report",
                           return_value={"status": "ok", "bots": [{"name": "Bot", "in_group": True}]}),
              patch.object(instance_preflight.repair, "read_items", return_value=[])):
            report = instance_preflight.report(world, None, (0, (1, 2), 3, 4), ["34"])
        self.assertEqual(report["assigned_roles"], {"tank": ["Guide"], "healer": [], "dps": []})
        self.assertEqual(report["unassigned_members"], ["Bot"])
        self.assertIsNone(report["ready_check"])
        self.assertEqual(report["personal_lockouts"]["scope"], "self")
        self.assertTrue(report["playerbots"]["bots"][0]["in_group"])
        self.assertEqual(report["local_data"], {"travel_portals": True, "encounter_credits": False})


    def test_encounter_credits_require_a_mapping_for_the_requested_map(self):
        def lookup(kind, entry):
            if kind == "map":
                return {"instance_type": 2, "name": "Test Raid"}
            return {1144: {"map_id": 34}, 1084: {"map_id": 249}}.get(entry)

        cases = (
            ("empty export", [], False),
            ("another dungeon", [[1144, 0, encounter_data.KILL_CREATURE, 1716, 0]], False),
            ("unknown encounter", [[99999, 0, encounter_data.KILL_CREATURE, 10184, 0]], False),
            ("target kill credit", [[1084, 3, encounter_data.KILL_CREATURE, 10184, 0]], True),
            ("target spell credit", [[1084, 3, encounter_data.CAST_SPELL, 12345, 0]], True),
        )
        with (TemporaryDirectory() as folder,
              patch.object(instance_preflight.consumables, "list_items", return_value={"items": []}),
              patch.object(instance_preflight.repair, "read_items", return_value=[])):
            path = Path(folder)
            world = SimpleNamespace(
                play=SimpleNamespace(me=lambda: object()),
                instance_lockouts=SimpleNamespace(query=Mock(return_value={"status": "confirmed", "lockouts": []})),
                party=SimpleNamespace(group=None, snapshot=lambda: {"group": None, "ready_check": None}),
            )
            for name, credits, expected in cases:
                with self.subTest(name=name):
                    (path / encounter_data.FILENAME).write_text(
                        json.dumps({"build": encounter_data.BUILD, "credits": credits}), encoding="utf-8",
                    )
                    world.client_catalog = ClientCatalog(path)
                    world.client_catalog.lookup = lookup
                    report = instance_preflight.report(world, None, (0, (1, 2), 3, 4), ["249"])
                    self.assertIs(report["local_data"]["encounter_credits"], expected)


class InstanceAttemptsTests(unittest.TestCase):
    def test_retry_and_late_defeat_keep_timeline_scoped_to_boss_and_party(self):
        world = SimpleNamespace(
            map_id=34, char_guid=1, char_name="Hero", emit=Mock(),
            party=SimpleNamespace(group={"members": [{"name": "Ally", "guid": "2"}]}),
            quest_discovery=SimpleNamespace(creatures={23: {"name": "Boss"}}, prime_givers=Mock()),
        )
        tracker = instance_attempts.InstanceAttempts()
        engage = {"unit_guid": "5", "unit_entry": 23, "event": "engaged"}
        disengage = dict(engage, event="disengaged")
        tracker.observe_frame(world, engage)
        tracker.observe_frame(world, engage)
        tracker.observe_cast({"caster_guid": "6", "target_guid": "1", "spell_id": 9, "cast_time_ms": 20})
        tracker.observe_cast({"caster_guid": "5", "target_guid": "1", "spell_id": 10, "cast_time_ms": 1000})
        tracker.observe_interrupt({"caster_guid": "2", "target_guid": "5", "spell_id": 11, "interrupted_spell_id": 10})
        tracker.observe_death(world, 99)
        tracker.observe_death(world, 2)
        tracker.observe_frame(world, disengage)
        tracker.observe_frame(world, engage)
        tracker.observe_frame(world, disengage)
        tracker.observe_defeat(world, "5", "kill")
        tracker.execute(world, ["1"])
        first = json.loads(world.emit.call_args.kwargs["data"])["attempt"]
        tracker.execute(world, ["2"])
        second = json.loads(world.emit.call_args.kwargs["data"])["attempt"]
        self.assertEqual(first["outcome"], "disengaged")
        self.assertEqual(first["party_deaths"], 1)
        self.assertEqual([event["type"] for event in first["events"]],
                         ["engaged", "boss_cast_started", "boss_cast_interrupted", "party_member_down", "disengaged"])
        self.assertEqual((second["outcome"], second["defeat_source"]), ("defeated", "kill"))
