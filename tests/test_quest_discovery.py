import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import quests


class QuestObservationTests(unittest.TestCase):
    def test_poi_keeps_signed_coordinates_and_turn_in_index(self):
        header = BitWriter()
        header.bits(1, 20)
        header.bits(1, 18)
        header.bits(2, 21)
        body = struct.pack("<I5i11I", 0, -120, 44, -118, 46, -1,
                           1, 0, 0, 0, 2, 12, 0, 0, 0, 40, 1)
        decoded = quests.decode_poi(ByteReader(header.flush() + body + struct.pack("<I", 1)))
        self.assertEqual(decoded[40][0]["objective_index"], -1)
        self.assertEqual(decoded[40][0]["points"], [[-120, 44], [-118, 46]])

    def test_go_uses_the_nearer_objective_area(self):
        discovery = quests.QuestDiscovery(Mock())
        discovery.lookup_markers = Mock(return_value=[
            {"map": 0, "objective_index": 0, "points": [[120, 100]]},
            {"map": 0, "objective_index": 0, "points": [[10, 8], [12, 10]]},
        ])
        play = SimpleNamespace(walk_to=Mock(return_value="ok"))
        world = SimpleNamespace(map_id=0, pos=(9, 9, 25), play=play)
        navigation = SimpleNamespace(height=Mock(return_value=26))
        visited = discovery.go(world, BitWriter, navigation, 40, 0)
        navigation.height.assert_called_once_with(0, 11, 9, z=25)
        self.assertEqual(visited["destination"], (11, 9, 26))

    def test_object_response_keeps_localized_name_and_items(self):
        payload = (struct.pack("<II", 3, 100) + b"Sample Chest\x00" + bytes(6) + struct.pack("<I", 42) + bytes(31 * 4)
                   + struct.pack("<fBII", 1.0, 1, 321, 0))
        value = quests.decode_game_object(ByteReader(b"\x80" + struct.pack("<II", 99, len(payload)) + payload))
        self.assertEqual((value["entry"], value["name"], value["quest_items"]), (99, "Sample Chest", [321]))
        self.assertEqual(value["lock_id"], 42)
