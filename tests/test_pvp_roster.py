import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import WorldClient
from wowcli.gameplay import pvp
from wowcli.packet import ByteReader


PAIR = bytes.fromhex("000014858002064700000023064100000003")
SOLO = bytes.fromhex("00000c80020647000000")
JOIN = bytes.fromhex("a8230603")
LEFT = bytes.fromhex("16230603")
FIRST = str(0x0700000000000003)
SECOND = str(0x0700000000020022)


class PvpRosterTests(unittest.TestCase):
    def setUp(self):
        self.match = pvp.PvpMatch()
        self.events = []
        self.catalog = Mock()
        self.catalog.specialization_profile.side_effect = {
            71: {"name": "Arms", "class_id": 1, "role": "damage"},
            65: {"name": "Holy", "class_id": 2, "role": "healer"},
        }.get
        self.world = SimpleNamespace(
            map_id=559, char_guid=1, events=[], client_catalog=self.catalog,
            pos=(1, 2, 3), play=Mock(objs={}, combat=SimpleNamespace(auras={})),
            pvp_match=self.match,
            emit=lambda key, data: self.events.append((key, json.loads(data))),
        )

    def read(self, opcode, data):
        self.match.receive_roster(self.world, opcode, ByteReader(data))

    def test_snapshots_replace_opponents_and_skip_identical_repeats(self):
        self.assertIsNone(self.match.snapshot(self.world)["arena_opponents"])
        WorldClient.auto(self.world, 0x00BE, SOLO)
        self.assertEqual(self.events[0][0], "pvp_arena_opponents")
        self.assertEqual(self.events[0][1]["opponents"][0]["guid"], FIRST)
        self.read(0x00BE, PAIR)
        self.read(0x00BE, PAIR)
        self.assertEqual(len(self.events), 2)
        self.assertEqual(self.events, self.world.events)
        rows = self.match.snapshot(self.world)["arena_opponents"]
        self.assertEqual(rows, [
            {"guid": FIRST, "class_id": 1, "specialization_id": 71, "specialization_name": "Arms", "role": "damage"},
            {"guid": SECOND, "class_id": 2, "specialization_id": 65, "specialization_name": "Holy", "role": "healer"},
        ])
        self.read(0x00BE, SOLO)
        self.assertEqual(self.match.snapshot(self.world)["arena_opponents"], rows[:1])
        self.match.reset()
        self.assertIsNone(self.match.snapshot(self.world)["arena_opponents"])

    def test_unselected_specialization_and_missing_data_are_not_guesses(self):
        self.read(0x00BE, bytes.fromhex("00000d8023060000000003"))
        unknown = self.match.snapshot(self.world)["arena_opponents"][0]
        self.assertIsNone(unknown["specialization_id"])
        self.assertIsNone(unknown["role"])
        self.catalog.specialization_profile.assert_not_called()
        self.catalog.specialization_profile.side_effect = FileNotFoundError
        self.read(0x00BE, SOLO)
        player = self.match.snapshot(self.world)["arena_opponents"][0]
        self.assertEqual(player["specialization_id"], 71)
        self.assertIsNone(player["specialization_name"])
        self.assertIsNone(player["class_id"])

    def test_teammate_events_are_bounded_and_only_retained_for_the_current_match(self):
        self.world.map_id = 489
        self.read(0x00BE, SOLO)
        self.assertEqual(self.events, [])
        WorldClient.auto(self.world, 0x1E2F, JOIN)
        WorldClient.auto(self.world, 0x0206, LEFT)
        result = self.match.snapshot(self.world)
        self.assertNotIn("arena_opponents", result)
        self.assertEqual(result["team_changes"], [
            {"map_id": 489, "change": "joined", "guid": SECOND},
            {"map_id": 489, "change": "left", "guid": SECOND},
        ])
        self.assertEqual(self.events, [("pvp_team_change", row) for row in result["team_changes"]])
        self.assertEqual(self.events, self.world.events)
        for _ in range(16):
            self.read(0x1E2F, JOIN)
        self.assertEqual(len(self.match.snapshot(self.world)["team_changes"]), 16)
        self.match.reset()
        self.assertEqual(self.match.snapshot(self.world)["team_changes"], [])
        self.world.map_id = 0
        self.read(0x0206, LEFT)
        self.assertNotIn("team_changes", self.match.snapshot(self.world))

    def test_invalid_packet_leaves_last_observations_intact(self):
        self.read(0x00BE, SOLO)
        for opcode, data in ((0x00BE, PAIR[:-1]), (0x00BE, PAIR + b"x"),
                             (0x00BE, bytes.fromhex("0000148480020647000000020647000000")),
                             (0x00BE, b"\xff\xff\xff"), (0x1E2F, JOIN + b"x"), (0x0206, b"\0")):
            with self.subTest(opcode=opcode), self.assertRaises((ValueError, IndexError, struct.error)):
                self.read(opcode, data)
        self.assertEqual(len(self.events), 1)
        result = self.match.snapshot(self.world)
        self.assertEqual(len(result["arena_opponents"]), 1)
        self.assertEqual(result["team_changes"], [])
