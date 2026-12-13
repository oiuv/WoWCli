import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import battleground_packets as packets, battleground_queue


# Captured from two queue slots on an isolated build 18414 realm.
QUEUED = bytes.fromhex("3211200000000000000000030a03a4931b0001370700001e0000000011640100000006")
SECOND = bytes.fromhex("3211200000000000000000030a0240971b00019b0300001e0100000011640100000006")
INVITED = bytes.fromhex("83a100010000000001000000111eb1121c00065a409c00005a030000000003e9010000")
ACTIVE = bytes.fromhex("813c00b1121c00000000001e114f0e00005a000000005ae9010000030601000000010000000003")
FAILED = bytes.fromhex("f039d7ef00000000000000000400000024800011001e")
CLEARED = bytes.fromhex("40971b000000000001000000440306")


LISTING = bytes.fromhex("640000002d0000005a640000000e010000020000000e0100005a2d0000004400000000")


def _catalog():
    strings = bytearray(b"\0")
    rows = []
    for entry, map_id, name in [(2, 489, "Warsong Gulch"), (3, 529, "Arathi Basin"), (4, 559, "Nagrand Arena")]:
        fields = [entry, map_id] + [-1] * 15 + [4 if entry == 4 else 3, 0, len(strings), 5, 0, 10, 90] + [0] * 6
        rows.append(struct.pack("<30i", *fields))
        strings.extend(name.encode() + b"\0")
    header = struct.pack("<4s4I", b"WDBC", len(rows), 30, 120, len(strings))
    catalog = ClientCatalog()
    catalog.tables["battleground"] = (ClientTable(header + b"".join(rows) + strings), "BattlemasterList.dbc")
    return catalog


class BattlegroundQueueTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(char_guid=0x0700000000000002, map_id=0, events=[], bg_slot=None,
                                     emit=Mock(), send_packet=Mock(), bg_queue_leave=Mock(), accept_bg=Mock(),
                                     client_catalog=_catalog(), pump=Mock(),
                                     play=SimpleNamespace(_wait=lambda test, _: test(), player_level=lambda: 90))
        self.tracker = battleground_queue.Queues()
        clock = patch.object(battleground_queue.time, "monotonic", return_value=50.0)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def receive(self, opcode, raw):
        self.tracker.receive(self.world, opcode, ByteReader(raw))

    def query(self, *args):
        self.tracker.execute(self.world, "bg-queues", list(args))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def rated_party(self, count=10):
        members = [{"name": f"Player{i}", "online": True} for i in range(count)]
        self.world.party = SimpleNamespace(group={"leader_guid": str(self.world.char_guid), "group_type": 2,
                                                  "lfg": False, "members": members})
        return self.world.party.group

    def test_rated_requires_full_online_group_and_explicit_group_action(self):
        self.world.party = SimpleNamespace(group=None)
        self.assertEqual(self.tracker.join_rated(self.world)["status"], "not_grouped")
        group = self.rated_party(9)
        self.assertEqual(self.tracker.join_rated(self.world)["status"], "party_size")
        group = self.rated_party()
        group["members"][2]["online"] = False
        self.assertEqual(self.tracker.join_rated(self.world)["offline"], ["Player2"])
        group["leader_guid"] = "2"
        self.assertEqual(self.tracker.join_rated(self.world)["status"], "not_leader")
        self.rated_party()
        for args in (["100"], ["rated", "oops"], ["2", "group", "extra"]):
            with self.assertRaises(ValueError):
                self.tracker.join(self.world, args, 9)
        self.receive(packets.QUEUED, QUEUED)
        self.assertEqual(self.tracker.join_rated(self.world)["status"], "already_queued")
        self.world.send_packet.assert_not_called()

    def test_rated_request_and_fresh_queue_response(self):
        self.rated_party()
        self.tracker.join(self.world, ["100", "group"], 9)
        self.world.send_packet.assert_called_once_with(0x0674, b"")
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"])["status"], "unconfirmed")
        self.world.send_packet.side_effect = lambda *_: self.receive(packets.QUEUED, QUEUED)
        self.assertEqual(self.tracker.join_rated(self.world)["status"], "unconfirmed")
        self.tracker.entries.clear()
        rated = bytearray(QUEUED)
        rated[13] = 100 ^ 1  # First byte of the packed battleground GUID.
        self.world.send_packet.side_effect = lambda *_: self.receive(packets.QUEUED, bytes(rated))
        self.tracker.join(self.world, ["rated"], 9)
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["slot"], result["request_sent"]), ("queued", 0, True))

    def test_rated_queue_identity_follows_matching_invite_but_not_a_reused_slot(self):
        rated = bytearray(QUEUED)
        rated[13] = 100 ^ 1
        self.receive(packets.QUEUED, bytes(rated))
        queued, = self.query()["queues"]
        self.assertFalse(queued["rated"])  # The wire flag is for rated arenas.
        self.assertTrue(queued["rated_battleground"])
        join = struct.pack("<I", queued["join_time_ms"])
        original = struct.pack("<I", packets.decode(packets.INVITED, ByteReader(INVITED))["join_time_ms"])
        self.receive(packets.INVITED, INVITED.replace(original, join))
        invite, = self.query()["queues"]
        self.assertEqual((invite["queue_id"], invite["battleground_id"]), (100, 2))
        self.assertTrue(invite["rated_battleground"])
        self.receive(packets.INVITED, INVITED)
        self.assertIsNone(self.query()["queues"][0]["rated_battleground"])

    def test_unrated_numeric_joins_still_use_regular_request(self):
        self.world.queue_bg_group = Mock()
        self.tracker.join(self.world, [], 9)
        self.world.queue_bg_group.assert_called_once_with(9, join_as_group=False)
        self.tracker.join(self.world, ["2", "group"], 9)
        self.world.queue_bg_group.assert_called_with(2, join_as_group=True)

    def test_list_shows_localized_metadata_without_queueing(self):
        self.world.play.player_level = lambda: 9
        self.tracker.execute(self.world, "bg-list", ["warSong", "Gulch"])
        entry, = json.loads(self.world.emit.call_args.kwargs["data"])["entries"]
        self.assertEqual((entry["id"], entry["map_ids"], entry["max_group_size"]), (2, [489], 5))
        self.assertFalse(entry["level_in_range"])
        self.assertEqual(self.tracker.info(self.world, ["a"])["status"], "choose_battleground")
        self.assertEqual(self.tracker.info(self.world, ["4"])["status"], "not_battleground_queue")
        self.assertEqual(self.tracker.info(self.world, ["404"])["status"], "not_found")
        with self.assertRaises(ValueError):
            self.tracker.info(self.world, [])
        self.world.send_packet.assert_not_called()

    def test_preview_matches_fresh_pvp_ui_response(self):
        self.world.send_packet.side_effect = lambda *_: self.receive(packets.LIST, LISTING)
        self.tracker.execute(self.world, "bg-info", ["Warsong"])
        self.world.send_packet.assert_called_once_with(0x1C41, struct.pack("<I", 2))
        data = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual(data["status"], "received")
        self.assertEqual(data["rewards"], {"win_conquest": 100, "win_honor": 270, "loss_honor": 45})
        self.assertEqual(data["bracket"], {"min_level": 90, "max_level": 90})
        self.assertEqual(data["client_instance_ids"], [])
        self.assertTrue(data["entry"]["level_in_range"])
        self.assertFalse(data["random_win_today"])
        self.assertFalse(data["weekend_win_today"])
        self.assertEqual(self.tracker.info(self.world, ["3"])["status"], "unconfirmed")
        self.world.send_packet.side_effect = None
        self.assertEqual(self.tracker.info(self.world, ["2"])["status"], "unconfirmed")
        npc = LISTING[:-5] + b"\x40" + LISTING[-4:]
        self.world.send_packet.side_effect = lambda *_: self.receive(packets.LIST, npc)
        self.assertEqual(self.tracker.info(self.world, ["2"])["status"], "unconfirmed")

    def test_visible_instances_and_length_validation(self):
        one = LISTING[:-1] + b"\x40" + struct.pack("<I", 17)
        self.assertEqual(packets.decode_list(ByteReader(one))["client_instance_ids"], [17])
        for raw in (one[:-1], LISTING + b"\0"):
            with self.assertRaises(ValueError):
                packets.decode_list(ByteReader(raw))

    def test_missing_data_does_not_break_numeric_queue_status(self):
        self.world.client_catalog._table = Mock(side_effect=FileNotFoundError)
        self.assertEqual(self.tracker.info(self.world, ["2"])["status"], "data_unavailable")
        self.receive(packets.QUEUED, QUEUED)
        row, = self.query()["queues"]
        self.assertIsNone(row["name"])
        self.assertEqual(row["battleground_id"], 2)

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
