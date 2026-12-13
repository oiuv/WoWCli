import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import environment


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
        self.assertEqual(self.query(), {"timers": [], "recent": []})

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
