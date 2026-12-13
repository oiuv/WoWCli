import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import calendar_packets, character_stats as stats


class PlayedTimeTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(
            char_guid=0x1234, char_name="Arda", emit=Mock(),
            play=SimpleNamespace(me=lambda: object(), player_level=lambda: 42,
                                 _wait=lambda check, timeout: check()), send_packet=Mock())

    def test_server_time_uses_fresh_realm_response_and_rolls_over_utc_midnight(self):
        def reply(opcode, body):
            self.assertEqual((opcode, body), (0x0640, b""))
            self.world.server_time_reply = stats.decode_server_time(struct.pack("<II", 1704067199, 61))

        self.world.send_packet.side_effect = reply
        cli.run_verb(self.world, None, "server-time", strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("server_time",))
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]),
                         {"server_time_unix": 1704067199, "server_time_utc": "2023-12-31T23:59:59Z",
                          "daily_reset_unix": 1704067260, "daily_reset_utc": "2024-01-01T00:01:00Z",
                          "daily_reset_in_seconds": 61})

    def test_login_clock_and_timezone_labels_are_independent_of_live_utc(self):
        packed = calendar_packets.encode_time("2024-01-01T08:00")
        self.world.login_clock = stats.decode_clock(stats.LOGIN_CLOCK, cli.ByteReader(
            struct.pack("<IIIIf", 0, packed, 0, packed, 1 / 60)))
        self.world.login_clock.update(stats.decode_clock(stats.TIMEZONES, cli.ByteReader(
            bytes.fromhex("0e 0c") + b"Etc/UTCUTC")))
        self.world.send_packet.side_effect = lambda *_: setattr(self.world, "server_time_reply", {"now": 1})
        found = stats.server_time(self.world)
        clock = found["login_clock"]
        self.assertEqual(clock["timezone_labels"], ["Etc/UTC", "UTC"])
        self.assertEqual(clock["local_time"], "2024-01-01T08:00")
        self.assertEqual(clock["secondary_local_time"], clock["local_time"])
        self.assertAlmostEqual(clock["minutes_per_second"], 1 / 60)
        self.assertEqual(self.world.server_time_reply, {"now": 1})
        self.assertEqual(calendar_packets.observed_utc_offset(clock["local_time"], 1704067259), 480)
        self.assertEqual(calendar_packets.observed_utc_offset("2023-12-31T20:30", 1704067200), -210)
        self.assertIsNone(calendar_packets.observed_utc_offset("2024-01-02T00:00", 1704067200))
        self.assertIsNone(calendar_packets.observed_utc_offset(None, 1704067200))

    def test_clock_rejects_wrong_sizes_and_invalid_game_speed(self):
        for op, payload in ((stats.TIMEZONES, b"\x0e\x0cUTC"), (stats.LOGIN_CLOCK, bytes(21)),
                            (stats.LOGIN_CLOCK, bytes(16) + struct.pack("<f", float("nan")))):
            with self.assertRaises(ValueError):
                stats.decode_clock(op, cli.ByteReader(payload))

    def test_server_time_timeout_bad_size_and_expired_reset(self):
        for size in (0, 7, 9):
            with self.assertRaises(ValueError):
                stats.decode_server_time(bytes(size))
        for delay, expected in ((0, 0), (86400, 86400), (0xFFFFFFFF, None)):
            row = stats.decode_server_time(struct.pack("<II", 1704067200, delay))
            self.assertEqual(row["daily_reset_in_seconds"], expected)
            self.assertEqual(row["daily_reset_utc"] is None, expected is None)
        self.world.server_time_reply = row
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            stats.server_time(self.world)
        with self.assertRaisesRegex(ValueError, "usage"):
            cli.run_verb(self.world, None, "server-time daily", strict=True)
        self.world.send_packet.assert_called_once_with(0x0640, b"")

    def test_session_uses_display_reply_and_returns_whole_seconds(self):
        def reply(opcode, body):
            self.assertEqual((opcode, body), (0x03F6, b"\x01"))
            self.world.played_time_reply = stats.decode_played_time(struct.pack("<IIB", 90001, 62, 1))
        self.world.send_packet.side_effect = reply
        cli.run_verb(self.world, None, "played-time", strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("played_time",))
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]),
                         {"character": "Arda", "guid": "4660", "level": 42, "total_seconds": 90001, "level_seconds": 62})

    def test_no_reuse_of_an_old_counter_or_reply_for_a_different_display_request(self):
        self.world.played_time_reply = (250, 50, 0)
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            stats.played_time(self.world)
        self.world.send_packet.assert_called_once_with(stats.PLAYED_TIME_REQUEST, bytes(1))
        self.world.send_packet.side_effect = lambda *a: setattr(self.world, "played_time_reply", (251, 51, 1))
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            stats.played_time(self.world)

    def test_rejects_malformed_and_out_of_world_requests(self):
        for raw in (bytes(8), bytes(10), bytes(8) + b"\x02"):
            with self.assertRaises(ValueError):
                stats.decode_played_time(raw)
        self.world.play.me = lambda: None
        with self.assertRaisesRegex(ValueError, "character"):
            stats.played_time(self.world)
        with self.assertRaisesRegex(ValueError, "usage"):
            cli.run_verb(self.world, None, "played-time 1", strict=True)
        self.world.send_packet.assert_not_called()
