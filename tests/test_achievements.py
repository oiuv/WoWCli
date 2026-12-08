import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader
from wowcli.gameplay import achievements


class AchievementTests(unittest.TestCase):
    def test_login_keeps_character_and_account_progress_separate(self):
        journal = achievements.Achievements()
        world = SimpleNamespace()
        journal.receive(world, achievements.PLAYER_SNAPSHOT, ByteReader(bytes.fromhex("000023324000002000060000000000000000000000d518b21a00000000032d0e0000000206000300000000d518b21a")))
        journal.receive(world, achievements.ACCOUNT_SNAPSHOT, ByteReader(bytes.fromhex("0000380400730000000007d518b21a00000000155c140000")))
        self.assertEqual(journal.completed[6], {
            "achievement_id": 6, "completed_at": "2026-12-09T03:21", "completed_by_guid": None,
        })
        self.assertEqual(journal.progress_snapshot(None), {
            "character_snapshot_received": True, "account_snapshot_received": True,
            "character": [{"criterion_id": 3629, "count": 4294967298, "updated_at": "2026-12-09T03:21",
                           "elapsed_seconds": 0}],
            "account": [{"criterion_id": 5212, "count": 20, "updated_at": "2026-12-09T03:21",
                         "elapsed_seconds": 0}],
        })

    def test_account_counter_update_with_low_byte(self):
        journal = achievements.Achievements()
        world = SimpleNamespace(char_guid=0x0700000000003557, emit=Mock())
        # Live packet layout, with the character counter replaced.
        payload = bytes.fromhex("08301006000000005816000000000000e618b21a033456")
        journal.receive(world, achievements.ACCOUNT_PROGRESS, ByteReader(payload))
        self.assertEqual(journal.progress["account"][5720]["count"], 2)
        self.assertEqual(journal.progress["character"], {})
        world.emit.assert_called_once()

    def test_nearby_players_earned_announcements_do_not_change_local_journal(self):
        journal = achievements.Achievements()
        world = SimpleNamespace(char_guid=42, emit=Mock(), client_catalog=Mock())
        world.client_catalog.lookup.return_value = {"name": "Duel-icious"}
        row = {"achievement_id": 1157, "completed_by_guid": "77", "completed_at": "2026-12-09T03:21"}
        with patch.object(achievements.packets, "earned", return_value=(77, row)):
            journal.receive(world, achievements.EARNED, ByteReader(b""))
        self.assertEqual(journal.completed, {})
        world.emit.assert_not_called()

        row = dict(row, completed_by_guid="42")
        with patch.object(achievements.packets, "earned", return_value=(42, row)):
            journal.receive(world, achievements.EARNED, ByteReader(b""))
            journal.receive(world, achievements.EARNED, ByteReader(b""))
        self.assertEqual(journal.completed[1157], row)
        world.emit.assert_called_once()
