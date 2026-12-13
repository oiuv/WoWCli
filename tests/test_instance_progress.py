import json
import struct
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import encounter_data
from wowcli.cli import WorldClient, run_verb
from wowcli.gameplay import instance_lockouts, instance_progress


class InstanceProgressTests(unittest.TestCase):
    def setUp(self):
        records = {
            ("map", 389): {"name": "Ragefire Chasm", "instance_type": 1},
            ("map", 409): {"name": "Molten Core", "instance_type": 2},
            ("dungeon-encounter", 1446): {"name": "Lava Guard Gordoth", "map_id": 389, "index": 3},
            ("dungeon-encounter", 663): {"name": "Lucifron", "map_id": 409, "index": 0},
            ("map", 959): {"name": "Shado-Pan Monastery", "instance_type": 1},
            ("dungeon-encounter", 1306): {"name": "Taran Zhu", "map_id": 959, "index": 3},
            ("lfg-dungeon", 466): {"map_id": 959, "difficulty_id": 1},
            ("lfg-dungeon", 4): {"map_id": 389, "difficulty_id": 1},
            ("lfg-dungeon", 48): {"map_id": 409, "difficulty_id": 9},
        }
        self.world = SimpleNamespace(
            map_id=389, char_guid=21, dungeon_difficulty=1, raid_difficulty=3, events=[], emit=Mock(),
            play=SimpleNamespace(pending_worldport=None, objs={82: object()}),
            party=SimpleNamespace(group={"lfg": True, "lfg_dungeon_id": 4}),
            client_catalog=SimpleNamespace(
                lookup=lambda kind, entry: records.get((kind, entry)),
                map_difficulties={389: {1}, 409: {9}, 959: {1, 2}},
                encounter_credit_index=encounter_data.EncounterCredits(
                    {61528: [(1446, 1, 4)], 12118: [(663, 9, 0)]},
                    {123095: [(1306, 1, 466)]},
                    {466: [(1306, 1, 466)]},
                ),
                dungeon_encounter_names=lambda map_id, _: {
                    389: {3: (1446, "Lava Guard Gordoth")}, 409: {0: (663, "Lucifron")},
                    959: {3: (1306, "Taran Zhu")},
                }[map_id],
            ),
            instance_progress=instance_progress.InstanceProgress(),
            instance_lockouts=instance_lockouts.InstanceLockouts(),
        )
        self.world.instance_lockouts._request = Mock(return_value=[])

    def _snapshot(self):
        run_verb(self.world, None, "instance-progress", strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("instance_progress",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_dungeon_difficulty_confirms_the_same_party_and_separates_display(self):
        world = self.world
        world.map_id = 0
        group = {"guid": "8", "leader_guid": "21", "dungeon_difficulty": 1}
        world.party.group = group
        world.dungeon_difficulty = 2
        world.send_packet = Mock()
        world.set_dungeon_difficulty = WorldClient.set_dungeon_difficulty.__get__(world)

        def invoke(command):
            run_verb(world, None, command, strict=True)
            self.assertEqual(world.emit.call_args.args, ("dungeon_difficulty_result",))
            return json.loads(world.emit.call_args.kwargs["data"])

        current = invoke("difficulty status")
        self.assertEqual((current["status"], current["mode"], current["display_difficulty_id"]),
                         ("observed", "normal", 2))
        self.assertFalse(current["request_sent"])
        self.assertEqual(invoke("dungeon-difficulty normal")["status"], "already_set")
        world.char_guid = 22
        self.assertEqual(invoke("dungeon-difficulty heroic")["status"], "not_leader")
        world.send_packet.assert_not_called()
        world.char_guid = 21

        def echo(check, timeout):
            self.assertEqual(timeout, 3.5)
            self.assertFalse(check())
            world.party.group = dict(group, guid="9", dungeon_difficulty=2)
            self.assertFalse(check())
            world.party.group = dict(group, dungeon_difficulty=2)
            return check()

        world.play._wait = echo
        result = invoke("dungeon-difficulty heroic timeout=3.5")
        self.assertEqual((result["status"], result["request_sent"], result["difficulty_id"]), ("changed", True, 2))
        world.send_packet.assert_called_once_with(0x1A36, struct.pack("<I", 2))

    def test_dungeon_modes_and_validation(self):
        world = self.world
        world.set_dungeon_difficulty = Mock()
        for command, mode in (("difficulty", 2), ("dungeon-difficulty n", 1), ("difficulty 8", 8),
                              ("difficulty challenge", 8), ("difficulty h", 2)):
            run_verb(world, None, command, strict=True)
            world.set_dungeon_difficulty.assert_called_with(mode, 15.0)
        world.set_dungeon_difficulty.reset_mock()
        for args in ("status extra", "3", "h timeout=-1", "normal timeout=nan", "heroic timeout=inf",
                     "normal timeout=2 ignored", "normal delay=1"):
            with self.assertRaises(ValueError):
                run_verb(world, None, "difficulty " + args, strict=True)
        world.set_dungeon_difficulty.assert_not_called()

    def test_raid_difficulty_change_requires_the_server_echo(self):
        world = self.world
        world.map_id, world.party.group = 0, None
        world.send_packet = Mock()
        world.play._wait = Mock(return_value=False)
        run_verb(world, None, "raid-difficulty 25-heroic", strict=True)
        world.send_packet.assert_called_once_with(instance_progress.RAID_DIFFICULTY, bytes((6, 0, 0, 0)))
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["difficulty_id"]), ("unconfirmed", 3))

        def echo(condition, _timeout):
            self.assertFalse(condition())
            world.raid_difficulty = 6
            return condition()

        world.play._wait.side_effect = echo
        run_verb(world, None, "raid-difficulty 25-heroic", strict=True)
        self.assertEqual(world.emit.call_args.args, ("raid_difficulty_result",))
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["difficulty_id"]), ("changed", 6))

    def test_raid_difficulty_reads_the_roster_and_checks_local_restrictions(self):
        world = self.world
        world.raid_difficulty = None
        world.party.group = {"leader_guid": "22", "raid_difficulty": 4}
        world.send_packet = Mock()
        for command, status in (("raid-difficulty", "observed"),
                                ("raid-difficulty 25-normal", "already_set"),
                                ("raid-difficulty 25-heroic", "not_leader")):
            run_verb(world, None, command, strict=True)
            result = json.loads(world.emit.call_args.kwargs["data"])
            self.assertEqual((result["status"], result["difficulty_id"]), (status, 4))
        world.party.group["leader_guid"] = "21"
        run_verb(world, None, "raid-difficulty 25-heroic", strict=True)
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "inside_instance")
        world.send_packet.assert_not_called()

    def test_roster_zero_overrides_display_default_and_needs_a_fresh_roster(self):
        world = self.world
        world.map_id = 0
        world.party.group = {"guid": "9", "leader_guid": "21", "raid_difficulty": 0}
        world.send_packet = Mock()
        run_verb(world, None, "raid-difficulty", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["difficulty_id"], result["mode"], result["display_difficulty_id"]), (0, None, 3))

        def echo(condition, _timeout):
            self.assertFalse(condition())
            world.party.group = dict(world.party.group, raid_difficulty=3)
            return condition()

        world.play._wait = Mock(side_effect=echo)
        run_verb(world, None, "raid-difficulty 10-normal", strict=True)
        world.send_packet.assert_called_once_with(instance_progress.RAID_DIFFICULTY, bytes((3, 0, 0, 0)))
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["previous_difficulty_id"], result["difficulty_id"]),
                         ("changed", 0, 3))

    def test_character_echo_or_another_party_cannot_confirm_a_group_request(self):
        world = self.world
        world.map_id = 0
        world.send_packet = Mock()
        for new_group in ({"guid": "9", "raid_difficulty": 3}, {"guid": "10", "raid_difficulty": 4}, None):
            with self.subTest(group=new_group):
                world.raid_difficulty = 3
                world.party.group = {"guid": "9", "leader_guid": "21", "raid_difficulty": 3}

                def echo(condition, _timeout):
                    world.raid_difficulty = 4
                    world.party.group = new_group
                    return condition()

                world.play._wait = Mock(side_effect=echo)
                run_verb(world, None, "raid-difficulty 25-normal", strict=True)
                self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "unconfirmed")

    def test_bound_lockout_confirms_progress_without_recording_a_local_kill(self):
        world = self.world
        world.map_id, world.party.group = 409, None
        lockout = {"map_id": 409, "difficulty_id": 9, "instance_guid": "12345", "reset_seconds": 1200,
                   "expired": False, "encounter_mask": 1}
        world.instance_lockouts._request.return_value = [dict(lockout, difficulty_id=3, encounter_mask=2), lockout]
        result = self._snapshot()
        self.assertEqual(result["encounters"][0]["status"], "lockout_completed")
        self.assertEqual(result["realm_progress"]["source"], "instance_lockout")
        self.assertEqual(result["realm_progress"]["instance_guid"], "12345")
        self.assertEqual(result["defeats"], [])
        self.assertEqual(world.events, [])

    def test_finder_visit_does_not_use_personal_lockout_for_a_different_instance(self):
        world = self.world
        result = self._snapshot()
        self.assertEqual(result["realm_progress"]["status"], "finder_lockout_unavailable")
        self.assertEqual(result["encounters"][0]["status"], "unobserved")
        world.instance_lockouts._request.assert_not_called()

    def test_a_worldport_during_the_lockout_request_drops_the_old_snapshot(self):
        world = self.world
        world.map_id, world.party.group = 409, None

        def arriving(_, timeout):
            world.map_id = 389
            world.instance_progress.reset()
            return [{"map_id": 409, "difficulty_id": 9, "instance_guid": "12345", "reset_seconds": 1200,
                     "expired": False, "encounter_mask": 1}]

        world.instance_lockouts._request.side_effect = arriving
        result = self._snapshot()
        self.assertEqual(result["status"], "context_changed")
        self.assertEqual(result["map_id"], 389)
        self.assertNotIn("realm_progress", result)

    def test_export_and_load_realm_credit_modes(self):
        rows = [b"INSERT INTO `instance_encounters` VALUES "
                b"(1446,'DUNGEON_NORMAL',0,61528,4,'Gordoth'),"
                b"(663,'RAID_40MAN',0,12118,0,'Lucifron'),"
                b"(1395,'RAID_25MAN_LFR',1,128288,0,'Stone Guard');"]
        bundle = encounter_data.export_credits(rows)
        self.assertIn((663, 9, 0, 12118, 0), bundle["credits"])
        with TemporaryDirectory() as folder:
            directory = Path(folder)
            self.assertIsNone(encounter_data.load_credit_index(directory))
            (directory / encounter_data.FILENAME).write_text(json.dumps(bundle), encoding="utf-8")
            credits = encounter_data.load_credit_index(directory)
        self.assertEqual(credits.kills, {61528: [(1446, 1, 4)], 12118: [(663, 9, 0)]})
        self.assertEqual(credits.spells, {128288: [(1395, 7, 0)]})
        self.assertEqual(credits.scripted_finals, {})

    def test_credit_requires_same_map_and_visible_killer_and_is_deduplicated(self):
        tracker = self.world.instance_progress
        kill = {"target_entry": 12118, "target_guid": "1234", "source_guid": "82", "sequence": 1}
        tracker.observe_kill(self.world, kill)
        self.assertEqual(self._snapshot()["defeats"], [])

        self.world.map_id = 409
        self.world.party.group = None
        tracker.observe_kill(self.world, dict(kill, source_guid="777"))
        self.assertEqual(self._snapshot()["defeats"], [])
        tracker.observe_kill(self.world, kill)
        tracker.observe_kill(self.world, kill)
        result = self._snapshot()
        self.assertEqual(result["difficulty_id"], 9)
        self.assertEqual(result["encounters"][0]["status"], "defeat_observed")
        self.assertEqual(self.world.events, [("instance_boss_defeated", 663)])
        self.assertEqual([row["name"] for row in result["defeats"]], ["Lucifron"])
        self.assertIsNone(result["settlement"])

    def test_credit_spell_requires_current_map_difficulty_and_npc_cast_hit(self):
        tracker = self.world.instance_progress
        cast = {"spell_id": 123095, "caster_guid": "62", "hits": ["21"]}
        self.world.play.objs[62] = SimpleNamespace(kind="unit", entry=56884)
        tracker.observe_spell_credit(self.world, cast)
        self.assertFalse(self._snapshot()["defeats"])
        self.world.map_id = 959
        self.world.party.group = None
        self.world.dungeon_difficulty = 2
        tracker.observe_spell_credit(self.world, cast)
        self.world.dungeon_difficulty = 1
        tracker.observe_spell_credit(self.world, dict(cast, hits=[]))
        self.world.play.objs[21] = SimpleNamespace(kind="player", entry=1)
        tracker.observe_spell_credit(self.world, dict(cast, caster_guid="21"))
        self.assertFalse(self._snapshot()["defeats"])

        tracker.observe_spell_credit(self.world, cast)
        tracker.observe_settlement(self.world, {"dungeon_id": 466})
        defeat, = self._snapshot()["defeats"]
        self.assertEqual(defeat["source"], "encounter_credit_spell")
        self.assertEqual(defeat["credit_spell_id"], 123095)
        self.assertEqual(defeat["credit_caster_entry"], 56884)
        self.assertIsNone(defeat["target_guid"])
        self.assertEqual(self.world.events, [("instance_boss_defeated", 1306)])

    def test_matching_finder_settlement_credits_only_the_defined_scripted_final(self):
        tracker = self.world.instance_progress
        self.world.map_id = 959
        self.world.party.group = {"lfg": True, "lfg_dungeon_id": 466}
        tracker.observe_settlement(self.world, {"dungeon_id": 466})
        defeat, = self._snapshot()["defeats"]
        self.assertEqual(defeat["encounter_id"], 1306)
        self.assertEqual(defeat["source"], "dungeon_finder_settlement")
        self.assertEqual(defeat["final_for_dungeon_id"], 466)

    def test_lfg_settlement_is_retained_only_on_matching_instance_visit(self):
        tracker = self.world.instance_progress
        tracker.observe_settlement(self.world, {"dungeon_id": 48, "status": "completed"})
        self.assertIsNone(self._snapshot()["settlement"])
        completion = {"dungeon_id": 4, "status": "completed", "copper": 3500}
        tracker.observe_settlement(self.world, completion)
        self.assertEqual(self._snapshot()["settlement"], dict(completion, source="dungeon_finder"))
        tracker.reset()
        self.assertIsNone(self._snapshot()["settlement"])

    def test_history_retries_the_same_snapshot_without_hiding_live_progress(self):
        self.world.instance_journal = SimpleNamespace(save=Mock(side_effect=[sqlite3.OperationalError("locked"), None]))
        tracker = self.world.instance_progress
        tracker.observe_settlement(self.world, {"dungeon_id": 4, "copper": 3500})
        self.assertEqual(self.world.emit.call_args.args, ("instance_run_settled",))
        self.assertEqual(tracker.settlement["copper"], 3500)
        result = self._snapshot()
        self.assertEqual(result["history_visit_id"], tracker.history_visit_id)
        saved, retried = self.world.instance_journal.save.call_args_list
        self.assertEqual(saved, retried)

    def test_loot_from_a_previous_visit_does_not_enter_the_current_history(self):
        self.world.instance_journal = SimpleNamespace(save=Mock())
        tracker = self.world.instance_progress
        previous = tracker.visit_token
        tracker.reset()
        tracker.observe_loot(self.world, previous, "money", [{"received_copper": 3}])
        self.assertEqual(self._snapshot()["loot"]["money"], [])
        self.world.instance_journal.save.assert_not_called()
