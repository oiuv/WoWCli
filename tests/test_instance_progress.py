import json
import sqlite3
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import encounter_data
from wowcli.cli import run_verb
from wowcli.gameplay import instance_progress


class InstanceProgressTests(unittest.TestCase):
    def setUp(self):
        records = {
            ("map", 389): {"name": "Ragefire Chasm", "instance_type": 1},
            ("map", 409): {"name": "Molten Core", "instance_type": 2},
            ("dungeon-encounter", 1446): {"name": "Lava Guard Gordoth", "map_id": 389, "index": 3},
            ("dungeon-encounter", 663): {"name": "Lucifron", "map_id": 409, "index": 0},
            ("lfg-dungeon", 4): {"map_id": 389, "difficulty_id": 1},
            ("lfg-dungeon", 48): {"map_id": 409, "difficulty_id": 9},
        }
        self.world = SimpleNamespace(
            map_id=389, char_guid=21, dungeon_difficulty=1, raid_difficulty=3, events=[], emit=Mock(),
            play=SimpleNamespace(pending_worldport=None, objs={82: object()}),
            party=SimpleNamespace(group={"lfg": True, "lfg_dungeon_id": 4}),
            client_catalog=SimpleNamespace(
                lookup=lambda kind, entry: records.get((kind, entry)),
                map_difficulties={389: {1}, 409: {9}},
                encounter_credit_index={61528: [(1446, 1, 4)], 12118: [(663, 9, 0)]},
                dungeon_encounter_names=lambda map_id, _: {
                    389: {3: (1446, "Lava Guard Gordoth")}, 409: {0: (663, "Lucifron")},
                }[map_id],
            ),
            instance_progress=instance_progress.InstanceProgress(),
        )

    def _snapshot(self):
        run_verb(self.world, None, "instance-progress", strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("instance_progress",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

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
            by_creature = encounter_data.load_credit_index(directory)
        self.assertEqual(by_creature, {61528: [(1446, 1, 4)], 12118: [(663, 9, 0)]})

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
