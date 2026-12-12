import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader
from wowcli.gameplay import death_recovery


def corpse_reply(map_id=0, corpse_map_id=0):
    return ByteReader(b"\x10\x00" + struct.pack("<fIfif", 17.0, map_id, 100.0, corpse_map_id, -24.0))


class DeathRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.recovery = death_recovery.DeathRecovery()
        self.play = SimpleNamespace(
            me=Mock(), is_ghost=Mock(return_value=True), is_dead=Mock(return_value=True),
            corpse_query=Mock(), _wait=lambda predicate, timeout: predicate(), walk_to=Mock(),
        )
        self.world = SimpleNamespace(play=self.play, char_guid=123, map_id=0, pos=(100.0, -24.0, 17.0),
                                     emit=Mock(), release_spirit=Mock(), reclaim_corpse=Mock())

    def test_query_distinguishes_an_entrance_from_an_absent_corpse(self):
        self.play.corpse_query.side_effect = lambda: self.recovery.receive(
            self.world, death_recovery.CORPSE_QUERY_REPLY, corpse_reply(corpse_map_id=30))
        self.recovery.execute(self.world, "corpse-location", [], {})
        fields = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual(fields["corpse"], {"map_id": 0, "corpse_map_id": 30, "position": [100.0, -24.0, 17.0]})
        self.assertIsNone(fields["distance_yards"])
        self.assertEqual(self.recovery.return_or_reclaim(self.world, "corpse-return", 30), "corpse_on_other_map")
        self.play.walk_to.assert_not_called()

        self.play.corpse_query.side_effect = lambda: self.recovery.receive(
            self.world, death_recovery.CORPSE_QUERY_REPLY, ByteReader(bytes(22)))
        self.assertEqual(self.recovery.query(self.world), "not_found")
        self.assertIsNone(self.recovery.corpse)

    def test_reclaim_requires_ghost_range_and_an_elapsed_server_delay(self):
        self.recovery.receive(self.world, death_recovery.CORPSE_QUERY_REPLY, corpse_reply())
        self.world.pos = (141.0, -24.0, 17.0)
        self.assertEqual(self.recovery.return_or_reclaim(self.world, "corpse-reclaim", 30), "too_far")
        self.world.pos = (100.0, -24.0, 17.0)

        with patch.object(death_recovery.time, "monotonic", return_value=10):
            self.recovery.receive(self.world, death_recovery.CORPSE_RECLAIM_DELAY,
                                  ByteReader(b"\x00" + struct.pack("<I", 30000)))
            self.assertEqual(self.recovery.remaining_ms(), 30000)
            self.assertEqual(self.recovery.return_or_reclaim(self.world, "corpse-reclaim", 30), "waiting")
        self.world.reclaim_corpse.assert_not_called()

        def server_resurrect(guid):
            self.play.is_ghost.return_value = False
            self.play.is_dead.return_value = False
            self.recovery.receive(self.world, death_recovery.DEATH_RELEASE_LOCATION,
                                  ByteReader(struct.pack("<Ifff", 0xFFFFFFFF, 0, 0, 0)))

        self.world.reclaim_corpse.side_effect = server_resurrect
        with patch.object(death_recovery.time, "monotonic", return_value=41):
            self.assertEqual(self.recovery.return_or_reclaim(self.world, "corpse-reclaim", 30), "resurrected")
        self.world.reclaim_corpse.assert_called_once_with(123)
        self.assertIsNone(self.recovery.corpse)
        self.assertIsNone(self.recovery.remaining_ms())

    def test_disconnected_deck_reports_no_path_without_reclaiming(self):
        self.recovery.receive(self.world, death_recovery.CORPSE_QUERY_REPLY, corpse_reply())
        self.world.pos = (240., -24., 17.)
        self.play.walk_to.return_value = "no_path"
        self.assertEqual(self.recovery.return_or_reclaim(self.world, "corpse-return", 20), "no_path")
        self.world.reclaim_corpse.assert_not_called()

    def test_zero_delay_replaces_an_active_reclaim_timer(self):
        for payload in (b"", b"\x80"):
            with self.subTest(payload=payload), patch.object(death_recovery.time, "monotonic", return_value=10):
                self.recovery.receive(self.world, death_recovery.CORPSE_RECLAIM_DELAY,
                                      ByteReader(b"\x00" + struct.pack("<I", 30000)))
                self.assertEqual(self.recovery.remaining_ms(), 30000)
                self.recovery.receive(self.world, death_recovery.CORPSE_RECLAIM_DELAY, ByteReader(payload))
                self.assertEqual(self.recovery.remaining_ms(), 0)
                self.assertEqual(self.world.emit.call_args.args, ("corpse_reclaim_delay",))
                self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]), {"remaining_ms": 0})

    def test_release_reports_the_change_observed_on_the_character(self):
        self.play.is_ghost.return_value = False
        self.world.release_spirit.side_effect = lambda: setattr(self.play.is_ghost, "return_value", True)
        self.assertEqual(self.recovery.release(self.world), "released")
        self.assertEqual(self.recovery.release(self.world), "already_released")
        self.world.release_spirit.assert_called_once_with()
