import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import experience as xp


OTHER = bytes.fromhex("8000") + struct.pack("<BfI", 0, 1.0, 180)
KILL = bytes.fromhex("1140") + struct.pack("<Bf", 0, 1.0) + bytes.fromhex("f010") + struct.pack("<II", 80, 50) + b"\x60"
LEVEL = struct.pack("<6iII5i", 25, 2, 1, 3, 0, -1, 0, 12, 20, 0, 0, 0, 0)


class ExperienceTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.emit = Mock()
        self.world.char_guid = 55
        self.me = cli.TrackedObject(55, 4)
        self.me.fields.update({cli.UF_UNIT_LEVEL: 11, cli.UF_PLAYER_MAX_LEVEL: 90,
                               cli.UF_PLAYER_XP: 1050, cli.UF_PLAYER_NEXT_XP: 2200,
                               cli.UF_PLAYER_REST_XP: 130, cli.UF_PLAYER_FLAGS: 0x20})
        self.world.play.objs[55] = self.me

    def event(self, name):
        self.assertEqual(self.world.emit.call_args.args, (name,))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def query(self, args=""):
        cli.run_verb(self.world, None, "experience " + args, strict=True)
        return self.event("experience")

    def test_kill_includes_victim_and_bonus(self):
        self.world.auto(xp.XP_GAIN, KILL)
        row = self.event("xp_gain")
        self.assertEqual(row, {"amount": 80, "victim_guid": str(0xF111000000000061),
                               "base": 50, "bonus": 30, "recruit_bonus": False})
        progress = self.query()
        self.assertEqual(progress["remaining"], 1150)
        self.assertEqual(progress["rested_xp"], 130)
        self.assertTrue(progress["resting"])
        self.assertFalse(progress["xp_disabled"])
        self.assertEqual(progress["recent"], [dict(event="xp_gain", **row)])

    def test_exploration_and_level_do_not_double_count(self):
        self.world.auto(xp.XP_GAIN, OTHER)
        self.assertIsNone(self.event("xp_gain")["victim_guid"])
        self.world.auto(xp.LEVEL_UP, LEVEL)
        level = self.event("level_up")
        self.assertEqual((level["level"], level["health_delta"], level["mana_delta"]), (12, 25, 20))
        self.assertEqual(level["stat_deltas"]["spirit"], -1)
        self.world.auto(xp.EXPLORATION, struct.pack("<II", 9, 180))
        self.assertEqual(self.event("area_discovered"), {"area_id": 9, "reported_xp": 180})
        row = self.query("limit=2")
        self.assertEqual(row["session_xp"], 180)
        self.assertEqual([r["event"] for r in row["recent"]], ["level_up", "area_discovered"])
        self.assertEqual(self.query("limit=0")["recent"], [])

    def test_cap_and_disabled_xp(self):
        self.me.fields.update({cli.UF_UNIT_LEVEL: 90, cli.UF_PLAYER_FLAGS: 0x02000000})
        self.world.auto(xp.EXPLORATION, struct.pack("<II", 9, 0))
        row = self.query()
        self.assertTrue(row["at_max_level"] and row["xp_disabled"])
        self.assertFalse(row["resting"])
        self.assertIsNone(row["remaining"])
        self.assertEqual(row["session_xp"], 0)

    def test_session_total_outlives_history_but_resets_on_logout(self):
        for _ in range(55):
            self.world.auto(xp.XP_GAIN, OTHER)
        row = self.query("limit=50")
        self.assertEqual((len(row["recent"]), row["session_xp"]), (50, 55 * 180))
        self.world.auto(cli.SMSG_LOGOUT_COMPLETE, b"")
        self.assertFalse(self.world.experience.history)
        self.assertEqual(self.world.experience.total, 0)
        with self.assertRaises(ValueError):
            self.query()

    def test_malformed_packets_do_not_inflate_total(self):
        for op, message in [(xp.XP_GAIN, OTHER + b"x"), (xp.LEVEL_UP, LEVEL[:-1]),
                            (xp.XP_GAIN, KILL[:-5] + struct.pack("<I", 99) + b"\x60")]:
            with self.assertRaises(ValueError):
                self.world.experience.receive(self.world, op, cli.ByteReader(message))
        self.assertEqual(self.query()["session_xp"], 0)
        self.assertFalse(self.query()["recent"])

    def test_invalid_limits(self):
        for args in ("3", "limit=-1", "limit=51", "limit=1 limit=2"):
            with self.assertRaises(ValueError):
                self.query(args)
