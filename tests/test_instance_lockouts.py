import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader, run_verb
from wowcli.gameplay import calendar_packets, instance_lockouts


# Two ten-bit headers after the twenty-bit count, followed by the aligned rows.
# Row GUID 0x0807060504030201 has every byte present. Row GUID 0x34 is sparse.
LOCKOUT_REPLY = (
    bytes.fromhex("00 00 2E FC 60 09 06 04 02 00")
    + struct.pack("<iI", 7200, 0x12)
    + bytes.fromhex("03") + struct.pack("<II", 1008, 5) + bytes.fromhex("05 07")
    + bytes.fromhex("35") + struct.pack("<iIII", -12, 0, 33, 2)
)


class InstanceLockoutTests(unittest.TestCase):
    def test_calendar_change_matches_the_instance_counter_and_is_independent_of_the_list(self):
        tracker = instance_lockouts.InstanceLockouts()
        world = SimpleNamespace(map_id=542, instance_lockouts=tracker, emit=Mock(), send_packet=Mock())
        # ID 0x04030201, all four counter bytes present. Calendar masks differ by direction.
        timestamp = calendar_packets.encode_time("2026-12-13T19:40")
        added = struct.pack("<BI3BIBIi", 0xF0, 2, 0, 5, 2, 542, 3, timestamp, 902)
        removed = struct.pack("<IIB4B", 2, 542, 0xC3, 3, 5, 0, 2)
        tracker.receive(ByteReader(LOCKOUT_REPLY))
        saved = tracker.rows[0]
        self.assertEqual(saved["instance_id"], 0x04030201)
        for opcode, raw, action in ((0x0CAB, added, "added"), (0x11E0, removed, "removed")):
            self.assertIn(opcode, instance_lockouts.REPLIES)
            tracker.handle_packet(world, opcode, ByteReader(raw))
            self.assertEqual(world.emit.call_args.args, ("calendar_lockout_change",))
            info = json.loads(world.emit.call_args.kwargs["data"])
            self.assertEqual(info["action"], action)
            self.assertEqual((info["instance_id"], info["difficulty_id"], info["map_id"]), (0x04030201, 2, 542))
            if action == "added":
                self.assertEqual(info["realm_time"], "2026-12-13T19:40")
                self.assertEqual(info["reset_seconds"], 902)
            else:
                self.assertNotIn("reset_seconds", info)
            for body in (raw[:-1], raw + b"x"):
                with self.assertRaises((ValueError, IndexError, struct.error)):
                    tracker.handle_packet(world, opcode, ByteReader(body))
            tracker.leave_map()
            run_verb(world, None, "instance-lockouts notices", strict=True)
            self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["last_calendar_change"], info)
            self.assertIs(tracker.rows[0], saved)
        world.send_packet.assert_not_called()

    def test_transfer_and_save_notices_are_observations_without_a_lockout_query(self):
        tracker = instance_lockouts.InstanceLockouts()
        world = SimpleNamespace(map_id=543, instance_lockouts=tracker, emit=Mock(), send_packet=Mock())

        def notices():
            run_verb(world, None, "instance-lockouts notices", strict=True)
            self.assertEqual(world.emit.call_args.args, ("instance_save_notices",))
            return json.loads(world.emit.call_args.kwargs["data"])

        def observe(op, value):
            self.assertIn(op, instance_lockouts.REPLIES)
            tracker.handle_packet(world, op, ByteReader(struct.pack("<I", value)))

        self.assertEqual(notices(), {"last_created": None, "on_transfer": None, "last_calendar_change": None})
        observe(0x189B, 42)
        self.assertIsNone(notices()["on_transfer"])
        observe(0x10E0, 0)
        self.assertFalse(notices()["on_transfer"]["has_saves"])
        with patch.object(instance_lockouts.time, "monotonic", return_value=40) as clock:
            tracker.handle_packet(world, 0x1EAE, ByteReader(b"\0"))
            self.assertEqual(world.emit.call_args.args, ("instance_save_created",))
            self.assertFalse(notices()["on_transfer"]["has_saves"])
            tracker.leave_map()
            world.map_id = 0
            clock.return_value = 43.5
            self.assertIsNone(notices()["on_transfer"])
            self.assertEqual(notices()["last_created"], {"observed_map_id": 543, "flag": False, "age_ms": 3500})
        observe(0x10E0, 1)
        observe(0x189B, 543)
        observe(0x189B, 1008)
        self.assertEqual(notices()["on_transfer"], {"has_saves": True, "reported_map_ids": [543, 1008]})
        for op, body in ((0x1EAE, b""), (0x1EAE, bytes(2)), (0x10E0, b"\x02\x00\x00\x00"), (0x189B, bytes(5))):
            with self.assertRaises((ValueError, struct.error, IndexError)):
                tracker.handle_packet(world, op, ByteReader(body))
        self.assertEqual(notices()["on_transfer"]["reported_map_ids"], [543, 1008])
        observe(0x10E0, 0)
        self.assertEqual(notices()["on_transfer"], {"has_saves": False, "reported_map_ids": []})
        self.assertIsNone(tracker.rows)
        world.send_packet.assert_not_called()

    @patch("wowcli.gameplay.instance_lockouts.time.monotonic", return_value=40.0)
    def test_exit_warning_requires_a_realm_clear_or_a_new_map(self, clock):
        tracker = instance_lockouts.InstanceLockouts()
        world = SimpleNamespace(instance_lockouts=tracker, emit=Mock(), map_id=34)

        def query():
            run_verb(world, None, "instance-exit-warning", strict=True)
            self.assertEqual(world.emit.call_args.args, ("instance_exit_warning",))
            return json.loads(world.emit.call_args.kwargs["data"])

        self.assertIn(0x0D82, instance_lockouts.REPLIES)
        self.assertEqual(query()["status"], "unobserved")
        tracker.handle_packet(world, 0x0D82, ByteReader(struct.pack("<II", 60000, 1)))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]),
                         {"status": "active", "map_id": 34, "time_limit_ms": 60000, "estimated_remaining_ms": 60000})
        clock.return_value = 51.5
        self.assertEqual(query()["estimated_remaining_ms"], 48500)
        clock.return_value = 101.0
        self.assertEqual(query()["status"], "elapsed")
        self.assertEqual(query()["estimated_remaining_ms"], 0)
        tracker.handle_packet(world, 0x0D82, ByteReader(bytes(8)))
        self.assertEqual(query()["status"], "cleared")
        world.map_id = 0
        self.assertEqual(query()["status"], "unobserved")
        tracker.leave_map()
        world.map_id = 34
        self.assertEqual(query()["status"], "unobserved")
        with self.assertRaises(ValueError):
            run_verb(world, None, "instance-exit-warning accept", strict=True)

    def test_bad_exit_warning_cannot_clear_an_active_countdown(self):
        tracker = instance_lockouts.InstanceLockouts()
        world = SimpleNamespace(emit=Mock(), map_id=33)
        tracker.handle_packet(world, 0x0D82, ByteReader(struct.pack("<II", 60000, 1)))
        for raw in (bytes(7), bytes(9), struct.pack("<II", 0, 1), struct.pack("<II", 42, 0)):
            with self.assertRaises((ValueError, struct.error, IndexError)):
                tracker.handle_packet(world, 0x0D82, ByteReader(raw))
        self.assertEqual(tracker._exit_snapshot(world)["status"], "active")
        world.emit.assert_called_once()

    @patch("wowcli.gameplay.instance_lockouts.time.monotonic", return_value=80.0)
    def test_schedule_tracks_the_latest_realm_warning_for_this_visit(self, clock):
        tracker = instance_lockouts.InstanceLockouts()
        catalog = SimpleNamespace(lookup=lambda kind, entry: {"name": {33: "Shadowfang Keep", 2: "Heroic"}[entry]})
        world = SimpleNamespace(instance_lockouts=tracker, emit=Mock(), client_catalog=catalog, map_id=33)

        def read():
            run_verb(world, None, "instance-reset-time", strict=True)
            self.assertEqual(world.emit.call_args.args, ("instance_reset_time",))
            return json.loads(world.emit.call_args.kwargs["data"])

        self.assertIn(0x0CAF, instance_lockouts.REPLIES)
        self.assertEqual(read()["status"], "unobserved")
        packet = struct.pack("<BIBII", 0, 33, 4, 7200, 2)
        tracker.handle_packet(world, 0x0CAF, ByteReader(packet))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]), {
            "status": "scheduled", "map_id": 33, "map_name": "Shadowfang Keep",
            "difficulty_id": 2, "difficulty_name": "Heroic", "message": "welcome", "message_code": 4,
            "reported_seconds": 7200, "estimated_remaining_seconds": 7200,
            "reported_locked": False, "reported_extended": False,
        })
        clock.return_value += 10.25
        self.assertEqual(read()["estimated_remaining_seconds"], 7190)
        for code, kind, seconds in ((1, "hours", 3600), (2, "minutes", 900), (3, "soon", 300)):
            tracker.handle_packet(world, 0x0CAF, ByteReader(struct.pack("<BIBII", 0xc0, 33, code, seconds, 2)))
            row = read()
            self.assertTrue(row["reported_locked"] and row["reported_extended"])
            self.assertEqual((row["message"], row["estimated_remaining_seconds"]), (kind, seconds))
        tracker.handle_packet(world, 0x0CAF, ByteReader(struct.pack("<BIBII", 0, 34, 4, 7000, 2)))
        with self.assertRaises(ValueError):
            tracker.handle_packet(world, 0x0CAF, ByteReader(packet + b"X"))
        clock.return_value += 301
        self.assertEqual(read()["status"], "elapsed")
        self.assertIsNone(tracker.rows)
        tracker.leave_map()
        self.assertEqual(read()["status"], "unobserved")
        with self.assertRaises(ValueError):
            run_verb(world, None, "instance-reset-time confirm=1", strict=True)

    def test_decode_packed_guid_and_flags(self):
        raid, dungeon = instance_lockouts.decode_reply(ByteReader(LOCKOUT_REPLY))
        self.assertEqual(raid, {"instance_guid": str(0x0807060504030201), "instance_id": 0x04030201,
                                "map_id": 1008, "difficulty_id": 5,
                                "reset_seconds": 7200, "encounter_mask": 0x12, "extended": False, "expired": False})
        self.assertEqual(dungeon, {"instance_guid": str(0x34), "instance_id": 0x34, "map_id": 33, "difficulty_id": 2,
                                    "reset_seconds": 0, "encounter_mask": 0, "extended": True, "expired": True})
        with self.assertRaises(ValueError):
            instance_lockouts.decode_reply(ByteReader(LOCKOUT_REPLY + b"\0"))

    def test_command_distinguishes_filtered_empty_reply_and_timeout(self):
        tracker = instance_lockouts.InstanceLockouts()
        catalog = SimpleNamespace(lookup=Mock(side_effect=FileNotFoundError))
        world = SimpleNamespace(instance_lockouts=tracker, client_catalog=catalog, send_packet=Mock(), emit=Mock())

        def query(command, reply=None):
            def wait(predicate, timeout):
                self.assertFalse(predicate())
                if reply is not None:
                    tracker.receive(ByteReader(reply))
                return predicate()

            world.play = SimpleNamespace(_wait=wait)
            run_verb(world, None, command, strict=True)
            world.send_packet.assert_called_with(instance_lockouts.REQUEST, b"")
            event = world.emit.call_args
            self.assertEqual(event.args[0], "instance_lockouts")
            return json.loads(event.kwargs["data"])

        filtered = query("instance-lockouts 33", LOCKOUT_REPLY)
        self.assertEqual((filtered["status"], filtered["map_id"]), ("confirmed", 33))
        row, = filtered["lockouts"]
        self.assertEqual(row["map_id"], 33)
        self.assertIsNone(row["map_name"])
        self.assertEqual(query("instance-lockouts"), {"status": "unconfirmed", "map_id": None, "lockouts": None})
        self.assertEqual(query("instance-lockouts", bytes(3)), {"status": "confirmed", "map_id": None, "lockouts": []})

    def test_accept_requires_warning_and_confirms_a_new_saved_instance(self):
        tracker = instance_lockouts.InstanceLockouts()
        catalog = SimpleNamespace(
            lookup=Mock(side_effect=lambda kind, entry: {"name": "Vaults", "instance_type": 2}),
            dungeon_encounter_names=Mock(return_value={1: (1395, "The Stone Guard")}),
        )
        world = SimpleNamespace(
            map_id=1008, instance_lockouts=tracker, client_catalog=catalog,
            party=SimpleNamespace(group={"raid_difficulty": 5}), send_packet=Mock(), emit=Mock(),
        )
        run_verb(world, None, "instance-lock-response accept confirm=1", strict=True)
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "no_pending_warning")
        world.send_packet.assert_not_called()

        tracker.handle_packet(world, 0x10E0, ByteReader(bytes(4)))
        tracker.receive_warning(world, ByteReader(struct.pack("<IIBB", 60000, 0x12, 0, 0)))
        args = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(args["status"], "pending")
        self.assertEqual(args["difficulty_id"], 5)
        self.assertEqual(args["completed_encounters"], [
            {"index": 1, "encounter_id": 1395, "name": "The Stone Guard"},
            {"index": 4, "encounter_id": None, "name": None},
        ])

        replies = iter((bytes(3), LOCKOUT_REPLY))

        def wait(predicate, seconds):
            tracker.receive(ByteReader(next(replies)))
            return predicate()

        world.play = SimpleNamespace(_wait=wait)
        run_verb(world, None, "instance-lock-response accept confirm=1", strict=True)
        self.assertEqual([call.args for call in world.send_packet.call_args_list], [
            (instance_lockouts.REQUEST, b""), (instance_lockouts.RESPOND, bytes([0x80])),
            (instance_lockouts.REQUEST, b""),
        ])
        data = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(data["status"], "accepted")
        self.assertEqual(data["lockout"]["completed_encounters"][0]["name"], "The Stone Guard")
        self.assertIsNone(tracker.warning)
        self.assertFalse(tracker.ownership["has_saves"])

    def test_reset_reports_all_replies_before_the_following_lockout_reply(self):
        tracker = instance_lockouts.InstanceLockouts()
        catalog = SimpleNamespace(lookup=Mock(side_effect=lambda kind, entry: {"name": str(entry)}))
        world = SimpleNamespace(instance_lockouts=tracker, client_catalog=catalog,
                                party=SimpleNamespace(group=None), char_guid=123,
                                map_id=33, send_packet=Mock(), emit=Mock())

        def wait(predicate, timeout):
            tracker.receive_reset(world, instance_lockouts.RESET_OCCUPIED, ByteReader(b""))
            tracker.receive_reset(world, instance_lockouts.RESET_FAILED, ByteReader(struct.pack("<BI", 0, 33)))
            tracker.receive_reset(world, instance_lockouts.RESET_DONE, ByteReader(struct.pack("<I", 36)))
            tracker.receive(ByteReader(bytes(3)))
            return predicate()

        world.play = SimpleNamespace(_wait=wait)
        run_verb(world, None, "instance-reset confirm=1", strict=True)
        self.assertEqual([call.args for call in world.send_packet.call_args_list], [
            (instance_lockouts.RESET, b""), (instance_lockouts.REQUEST, b""),
        ])
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]), {
            "status": "confirmed", "results": [
                {"map_id": 33, "map_name": "33", "status": "failed",
                 "reason_code": 0, "reason": "players_inside"},
                {"map_id": 36, "map_name": "36", "status": "reset"},
            ],
        })
        self.assertIsNone(tracker.reset_results)

    def test_reset_without_confirmation_or_leadership_sends_no_request(self):
        tracker = instance_lockouts.InstanceLockouts()
        world = SimpleNamespace(instance_lockouts=tracker,
                                party=SimpleNamespace(group={"leader_guid": "123"}), char_guid=456,
                                send_packet=Mock(), emit=Mock())
        with self.assertRaises(ValueError):
            run_verb(world, None, "instance-reset", strict=True)
        run_verb(world, None, "instance-reset confirm=1", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(result, {"status": "not_leader", "results": []})
        world.send_packet.assert_not_called()
