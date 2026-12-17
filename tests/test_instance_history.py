from contextlib import closing
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import run_verb
from wowcli.gameplay.instance_history import InstanceJournal


VISIT_ID = "26b3d85604b64e72809b1c1d040ffc82"
RECORD = {
    "map_id": 389, "map_name": "Ragefire Chasm", "difficulty_id": 1,
    "difficulty_name": "Normal", "instance_type": "dungeon",
    "defeats": [{"encounter_id": 1446, "name": "Lava Guard Gordoth"}],
    "settlement": {"dungeon_id": 4, "copper": 3500, "items": [{"id": 51999, "count": 1}]},
}


class InstanceHistoryTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "history.sqlite"

    def _journal(self, host="localhost", realm=1):
        journal = InstanceJournal(self.path, host, 3724, 8085, realm)
        self.addCleanup(journal.close)
        return journal

    def test_reopen_and_filter_an_observed_visit(self):
        journal = self._journal("LOCALHOST")
        journal.save(10, VISIT_ID, dict(RECORD, settlement=None))
        original = journal.visit(10, VISIT_ID)
        journal.save(10, VISIT_ID, RECORD)

        reopened = self._journal()
        saved = reopened.visit(10, VISIT_ID)
        self.assertEqual(saved["first_recorded_at"], original["first_recorded_at"])
        self.assertEqual(saved["settlement"], RECORD["settlement"])
        self.assertEqual(saved["loot"], {"items": [], "money": [], "currencies": []})
        reopened.save(10, VISIT_ID, dict(RECORD, loot={
            "items": [{"entry": 2589, "count": 2}], "money": [{"received_copper": 53}],
        }))
        new_summary, = reopened.recent(10, 389, 20)
        self.assertEqual((new_summary["looted_item_stacks"], new_summary["looted_copper"]), (1, 53))
        saved = reopened.visit(10, VISIT_ID)
        self.assertEqual(len(reopened.recent(10, 389, 20)), 1)
        self.assertEqual(reopened.recent(10, 409, 20), [])
        self.assertIsNone(reopened.visit(11, VISIT_ID))
        self.assertIsNone(self._journal(realm=2).visit(10, VISIT_ID))
        self.assertIsNone(self._journal("another-host").visit(10, VISIT_ID))
        with self.assertRaises(ValueError):
            reopened.save(11, VISIT_ID, RECORD)
        self.assertEqual(reopened.visit(10, VISIT_ID), saved)

    def test_currency_receipts_survive_reopening_and_summarize_by_currency(self):
        journal = self._journal()
        currencies = [
            {"currency_id": 738, "received_count": 3, "source_guid": "500"},
            {"currency_id": 738, "received_count": 2, "source_guid": "600"},
            {"currency_id": 395, "received_count": 1, "source_guid": "600"},
        ]
        journal.save(10, VISIT_ID, dict(RECORD, loot={"items": [], "money": [], "currencies": currencies}))
        reopened = self._journal()
        self.assertEqual(reopened.visit(10, VISIT_ID)["loot"]["currencies"], currencies)
        row, = reopened.recent(10, 389, 3)
        self.assertEqual(row["looted_currencies"], [
            {"currency_id": 395, "received_count": 1}, {"currency_id": 738, "received_count": 5},
        ])

    def test_unrelated_sqlite_file_is_left_intact(self):
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE unrelated (message TEXT)")
            db.execute("INSERT INTO unrelated VALUES ('keep')")
            db.commit()
        with self.assertRaisesRegex(ValueError, "supported WoWCli"):
            InstanceJournal(self.path, "localhost", 3724, 8085, 1)
        with closing(sqlite3.connect(self.path)) as db:
            self.assertEqual(db.execute("PRAGMA application_id").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT message FROM unrelated").fetchall(), [("keep",)])

    def test_commands_query_only_the_active_character(self):
        world = SimpleNamespace(
            char_guid=10, instance_journal=self._journal(), emit=Mock(),
            instance_progress=SimpleNamespace(flush_history=Mock()),
        )
        world.instance_journal.save(10, VISIT_ID, RECORD)
        run_verb(world, None, "instance-history 389 limit=1", strict=True)
        self.assertEqual(world.emit.call_args.args, ("instance_history",))
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(result["visits"][0]["visit_id"], VISIT_ID)
        self.assertTrue(result["visits"][0]["settled"])
        self.assertNotIn("settlement", result["visits"][0])
        run_verb(world, None, f"instance-visit {VISIT_ID}", strict=True)
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["visit"]["settlement"], RECORD["settlement"])
        world.char_guid = 11
        run_verb(world, None, f"instance-visit {VISIT_ID}", strict=True)
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "visit_not_found")
