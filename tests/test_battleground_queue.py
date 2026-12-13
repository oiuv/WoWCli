import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader
from wowcli.gameplay import battleground_packets as packets, battleground_queue


# Captured from two queue slots on an isolated build 18414 realm.
QUEUED = bytes.fromhex("3211200000000000000000030a03a4931b0001370700001e0000000011640100000006")
SECOND = bytes.fromhex("3211200000000000000000030a0240971b00019b0300001e0100000011640100000006")
INVITED = bytes.fromhex("83a100010000000001000000111eb1121c00065a409c00005a030000000003e9010000")
ACTIVE = bytes.fromhex("813c00b1121c00000000001e114f0e00005a000000005ae9010000030601000000010000000003")
FAILED = bytes.fromhex("f039d7ef00000000000000000400000024800011001e")
CLEARED = bytes.fromhex("40971b000000000001000000440306")


class BattlegroundQueueTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(char_guid=0x0700000000000002, map_id=0, events=[], bg_slot=None,
                                     emit=Mock(), send_packet=Mock(), bg_queue_leave=Mock(), accept_bg=Mock(),
                                     play=SimpleNamespace(_wait=lambda test, _: test()), pump=Mock())
        self.tracker = battleground_queue.Queues()
        clock = patch.object(battleground_queue.time, "monotonic", return_value=50.0)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def receive(self, opcode, raw):
        self.tracker.receive(self.world, opcode, ByteReader(raw))

    def query(self, *args):
        self.tracker.execute(self.world, "bg-queues", list(args))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_two_slots_failure_keeps_both_and_leaving_one_retains_the_other(self):
        self.receive(0x122E, QUEUED)
        self.receive(0x122E, SECOND)
        self.receive(0x1140, FAILED)
        snapshot = self.query()
        self.assertEqual([(q["slot"], q["battleground_id"], q["waited_ms"]) for q in snapshot["queues"]],
                         [(0, 2, 1847), (1, 3, 923)])
        self.assertEqual(snapshot["last_failure"]["reason"], "too_many_queues")
        self.assertIn(("bg_failed", 4), self.world.events)
        action = self.tracker.action(self.world, "bg-queue-leave", [])
        self.assertEqual(action["status"], "choose_slot")
        self.world.bg_queue_leave.assert_not_called()
        self.world.bg_queue_leave.side_effect = lambda slot: self.receive(0x0433, CLEARED)
        self.assertEqual(self.tracker.action(self.world, "bg-queue-leave", ["1"])["status"], "left")
        self.world.bg_queue_leave.assert_called_once_with(slot=1)
        self.assertEqual(self.world.bg_slot, 0)
        self.assertEqual([q["slot"] for q in self.query()["queues"]], [0])
        self.assertIn(("bg_cleared", 1), self.world.events)

    def test_invite_and_active_timers_map_and_team(self):
        self.receive(0x1EAF, INVITED)
        self.receive(0x122E, SECOND)
        self.clock.return_value += 2.5
        invite = self.query()["queues"][0]
        self.assertEqual((invite["status"], invite["invite_remaining_ms"], invite["map_id"]), ("confirm", 37500, 489))
        self.assertEqual(self.world.bg_slot, 0)
        self.assertEqual(self.tracker.action(self.world, "bg-accept", ["1"])["status"], "no_invitation")
        self.world.accept_bg.assert_not_called()
        self.world.accept_bg.side_effect = lambda slot: self.receive(0x1AAF, ACTIVE)
        self.assertEqual(self.tracker.action(self.world, "bg-accept", [])["status"], "entered")
        self.world.accept_bg.assert_called_once_with(slot=0)
        active = self.query()["queues"][0]
        self.assertEqual((active["team"], active["elapsed_ms"], active["map_id"]), ("alliance", 3663, 489))
        self.assertIn(("bg_active", 0), self.world.events)
        self.assertEqual(self.tracker.action(self.world, "bg-queue-leave", ["0"])["status"], "not_queued")

    def test_refresh_requires_fresh_reports_for_each_known_slot(self):
        self.receive(0x122E, QUEUED)
        self.receive(0x122E, SECOND)
        self.assertEqual(self.query("refresh")["status"], "unconfirmed")
        self.world.send_packet.assert_called_once_with(0x1F9E, b"")
        self.world.send_packet.side_effect = lambda *_: self.receive(0x122E, SECOND)
        partial = self.query("refresh")
        self.assertEqual((partial["status"], partial["refreshed_slots"]), ("partial", [1]))
        self.assertEqual(len(partial["queues"]), 2)
        self.world.send_packet.side_effect = lambda *_: (self.receive(0x122E, QUEUED), self.receive(0x122E, SECOND))
        self.assertEqual(self.query("refresh")["status"], "refreshed")

    def test_expired_invite_or_bad_slot_never_sends(self):
        self.receive(0x1EAF, INVITED)
        self.clock.return_value += 41
        self.assertEqual(self.tracker.action(self.world, "bg-accept", [])["status"], "expired")
        for args in (["2"], ["-1"], ["0", "1"]):
            with self.assertRaises(ValueError):
                self.tracker.action(self.world, "bg-accept", args)
        with self.assertRaises(ValueError):
            self.query("bad")
        self.world.accept_bg.assert_not_called()

    def test_unconfirmed_request_and_malformed_or_foreign_updates(self):
        self.receive(0x122E, SECOND)
        self.assertEqual(self.tracker.action(self.world, "bg-queue-leave", [])["status"], "unconfirmed")
        for opcode, raw in ((0x122E, QUEUED), (0x1EAF, INVITED), (0x1AAF, ACTIVE), (0x0433, CLEARED), (0x1140, FAILED)):
            for bad in (raw[:-1], raw + b"X"):
                with self.assertRaises((IndexError, ValueError, struct.error)):
                    self.receive(opcode, bad)
        with self.assertRaises(ValueError):
            self.receive(packets.CLEARED, CLEARED[:8] + struct.pack("<I", 2) + CLEARED[12:])
        self.world.char_guid += 1
        self.receive(0x0433, CLEARED)
        self.assertEqual(self.query()["queues"][0]["slot"], 1)
