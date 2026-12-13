import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import environment, group_combat


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.map_id = 1
        self.world.emit = Mock()
        self.world.send_packet = Mock()

    def last(self, event):
        self.assertEqual(self.world.emit.call_args.args, (event,))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def query(self, args=""):
        cli.run_verb(self.world, None, "environment " + args, strict=True)
        return self.last("environment")

    def start(self, timer, maximum, value, rate=-1, paused=0):
        self.world.auto(0x0E12, struct.pack("<IIIiIB", maximum, 0, timer, rate, value, paused))
        return self.last("environment_timer")

    def test_submerge_fatigue_and_recover_independently(self):
        with patch.object(environment.time, "monotonic", return_value=10) as clock:
            first = self.start(1, 180000, 180000)
            self.assertEqual((first["timer"], first["map_id"], first["status"]), ("breath", 1, "draining"))
            clock.return_value = 12.25
            self.start(0, 60000, 60000)
            clock.return_value = 13
            result = self.query("limit=0")
            self.assertEqual(result["recent"], [])
            breath, fatigue = result["timers"]
            self.assertEqual(breath["estimated_ms"], 177000)
            self.assertEqual(fatigue["seconds_to_limit"], 59.25)
            self.assertEqual(self.start(1, 180000, 175000, 10)["status"], "refilling")
            clock.return_value = 13.25
            self.assertEqual(self.query()["timers"][0]["seconds_to_limit"], 0.25)
            clock.return_value = 14
            self.assertEqual(self.query()["timers"][0]["estimated_ms"], 180000)
            self.world.auto(0x1026, struct.pack("<I", 1))
            last = self.last("environment_timer")
            self.assertEqual(last["status"], "stopped")
            self.assertEqual(self.query("limit=1")["recent"], [last])
            clock.return_value = 100
            timers = self.query()["timers"]
            self.assertEqual(len(timers), 1)
            self.assertEqual((timers[0]["timer"], timers[0]["estimated_ms"]), ("fatigue", 0))

    def test_paused_and_map_change_then_logout(self):
        with patch.object(environment.time, "monotonic", return_value=10) as clock:
            self.start(0, 60000, 14000, paused=1)
            clock.return_value = 45
            row = self.query()["timers"][0]
            self.assertEqual((row["status"], row["estimated_ms"], row["seconds_to_limit"]), ("paused", 14000, None))
        self.world.auto(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 0, 0, 1, 2, 3))
        self.assertEqual(self.query()["timers"], [])
        self.assertEqual(self.query()["recent"][0]["map_id"], 1)
        self.world.auto(cli.SMSG_LOGOUT_COMPLETE, b"")
        self.assertEqual(self.query(), {"timers": [], "recent": [], "recent_damage": [],
                                        "weather": None, "recent_weather": []})

    def test_weather_is_local_to_the_map_but_history_is_local_to_the_character(self):
        self.assertIsNone(self.query()["weather"])
        packet = struct.pack("<IfB", 5, 0.75, 1)
        self.world.auto(0x06AB, packet)
        rain = self.last("weather_changed")
        self.assertEqual(rain, {"state_id": 5, "state": "heavy_rain", "abrupt": True,
                                "map_id": 1, "intensity": 0.75})
        self.world.auto(0x06AB, packet)
        self.assertEqual(self.query()["recent_weather"], [rain])
        self.assertEqual(self.query("limit=0")["weather"], rain)
        self.world.auto(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 0, 0, 1, 2, 3))
        self.assertIsNone(self.query()["weather"])
        self.world.auto(0x06AB, struct.pack("<IfB", 901, 0.5, 0))
        unknown = self.last("weather_changed")
        self.assertEqual((unknown["state"], unknown["state_id"], unknown["map_id"]), ("unknown", 901, 0))
        self.assertEqual(self.query("limit=1")["recent_weather"], [unknown])
        self.world.auto(0x06AB, bytes(9))
        self.assertEqual(self.query()["weather"]["state"], "fine")
        self.world.auto(cli.SMSG_LOGOUT_COMPLETE, b"")
        self.assertEqual(self.query()["recent_weather"], [])

    def test_invalid_weather_never_replaces_a_valid_report(self):
        self.world.auto(0x06AB, bytes(9))
        for data in (bytes(10), bytes(8) + bytes([2]), struct.pack("<IfB", 4, float("nan"), 0)):
            with self.assertRaises(ValueError):
                self.world.environment.receive_weather(self.world, cli.ByteReader(data))
        self.assertEqual(self.query()["weather"]["state"], "fine")

    def test_damage_is_logged_for_the_observed_victim_only(self):
        self.world.char_guid = 0x0807060504030201
        payload = struct.pack("<BBI6BI3BI", 0xFD, 0x80, 135, 0, 9, 3, 6, 5, 7, 70, 3, 2, 4, 610)
        self.world.auto(0x0DF1, payload)
        row = self.last("combat_event")
        self.assertEqual((row["target_guid"], row["source_guid"]), (str(self.world.char_guid), None))
        self.assertEqual((row["type"], row["method"], row["cause"]), ("damage", "environment", "lava"))
        self.assertEqual((row["amount"], row["absorbed"], row["resisted"]), (610, 135, 70))
        self.assertIsNone(row["effective_amount"])
        self.assertEqual(self.query()["recent_damage"], [row])
        self.assertEqual(self.query("limit=0")["recent_damage"], [])
        totals = group_combat._recent(self.world.combat_log, [row["target_guid"]])
        self.assertEqual(totals[row["target_guid"]]["damage"], 0)
        self.world.emit.reset_mock()
        other = struct.pack("<BBIBBII", 4, 0, 0, 3, 2, 0, 110)
        self.world.auto(environment.DAMAGE, other)
        self.world.emit.assert_not_called()
        self.assertEqual(self.query()["recent_damage"], [row])
        cli.run_verb(self.world, None, "combat-log all type=damage limit=1", strict=True)
        latest = self.last("combat_log")["events"][0]
        self.assertEqual((latest["target_guid"], latest["cause"]), ("2", "fall"))

    def test_broken_damage_packets_leave_both_histories_untouched(self):
        raw = struct.pack("<BBIBBII", 4, 0, 0, 3, 1, 0, 150)
        for body in (raw[:-1], raw + b"x", b"\x06" + raw[1:], bytes(15)):
            with self.assertRaises((struct.error, ValueError)):
                self.world.play._on_packet(environment.DAMAGE, body)
        self.assertFalse(self.world.combat_log.events)
        self.assertFalse(self.query()["recent_damage"])

    def test_unseen_stop_invalid_updates_and_limits(self):
        self.world.auto(environment.STOP, struct.pack("<I", 2))
        self.world.emit.assert_not_called()
        self.start(1, 180000, 179000)
        for op, data in ((environment.START, b"short"), (environment.STOP, bytes(5)),
                         (environment.START, struct.pack("<IIIiIB", 180000, 0, 1, -1, 170000, 2))):
            with self.assertRaises((ValueError, struct.error)):
                self.world.play._on_packet(op, data)
        self.assertEqual(self.query()["timers"][0]["value_ms"], 179000)
        for bad in ("limit=51", "limit=-1", "off", "limit=0 limit=1"):
            with self.assertRaisesRegex(ValueError, "usage: environment"):
                self.query(bad)
