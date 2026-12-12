import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import quests, quest_turnins as turnins


def reply(*rows):
    writer = BitWriter()
    writer.bits(len(rows), 21)
    for _, entries in rows:
        writer.bits(len(entries), 22)
    body = bytearray(writer.flush())
    for quest, entries in rows:
        body.extend(struct.pack(f"<{len(entries) + 1}I", quest, *entries))
    return bytes(body)


class QuestTurninTests(unittest.TestCase):
    def setUp(self):
        self.discovery = quests.QuestDiscovery(None)
        self.play = SimpleNamespace(quest_log=lambda: {}, quest_status=lambda q: "complete",
                                    objs={}, _wait=lambda predicate, seconds: predicate())
        self.world = SimpleNamespace(play=self.play, pos=(0, 0, 0), send_packet=Mock(), emit=Mock())

    def query(self, *args):
        return self.discovery.execute(self.world, BitWriter, "quest-turnins", args)["quests"]

    def test_query_uses_fifty_slots_followed_by_count(self):
        request = turnins.request([123, 26353])
        self.assertEqual(struct.unpack("<51I", request), (123, 26353) + (0,) * 48 + (2,))
        self.assertEqual(len(turnins.request(list(range(1, 51)))), 204)
        self.assertEqual(self.query(), [])
        for args in (["0"], ["-1"], ["bad"], ["4294967296"], ["123"] * 51):
            with self.assertRaises(ValueError):
                self.query(*args)
        self.world.send_packet.assert_not_called()

    def test_mixed_replies_and_empty_results(self):
        packet = reply((123, [240, 42256]), (26353, [turnins.GO_MASK | 35]))
        self.assertEqual(turnins.decode(ByteReader(packet)), {
            123: [("unit", 240), ("unit", 42256)], 26353: [("go", 35)]})
        for empty in (b"\x00\x00", reply()):
            self.assertEqual(turnins.decode(ByteReader(empty)), {})
        for invalid in (b"", b"\x00", b"\x01\x00", packet[:-1], packet + b"!", reply((12, [0])), reply((12, [1]), (12, [1]))):
            with self.assertRaises(ValueError):
                turnins.decode(ByteReader(invalid))

    def test_active_log_and_visible_objects_are_distinct_from_possible_targets(self):
        self.play.quest_log = lambda: {123: {}, 45: {}, 46: {}}
        self.play.objs = {
            7: SimpleNamespace(kind="unit", entry=240, guid=7, position=lambda: (0, 10, 0)),
            8: SimpleNamespace(kind="unit", entry=240, guid=8, position=lambda: (3, 4, 0)),
            9: SimpleNamespace(kind="go", entry=240, guid=9, position=lambda: (0, 1, 0)),
        }
        self.discovery.quests = {q: {"title": str(q)} for q in self.play.quest_log()}

        def receive(op, data):
            if op == turnins.QUERY:
                packet = reply((45, [240 | turnins.GO_MASK]), (123, [240, 42256]))
                self.discovery.receive(turnins.REPLY, ByteReader(packet))
            elif op == quests.GAME_OBJECT_QUERY:
                self.assertEqual(data, struct.pack("<IB", 240, 0))
                self.discovery.game_objects[240] = {"name": "Chest"}
            elif op == quests.CREATURE_QUERY:
                self.discovery.creatures[struct.unpack("<I", data)[0]] = {"name": "Marshal"}

        self.world.send_packet.side_effect = receive
        go, missing, unit = self.query()
        self.assertEqual(go["targets"][0]["name"], "Chest")
        self.assertEqual(go["targets"][0]["visible"][0]["guid"], "9")
        self.assertEqual(missing, {"quest": 46, "title": "46", "status": "complete", "targets": []})
        self.assertEqual([o["guid"] for o in unit["targets"][0]["visible"]], ["8", "7"])
        self.assertEqual(unit["targets"][0]["visible"][0]["distance_yards"], 5.0)
        self.assertEqual(unit["targets"][1]["visible"], [])
        self.play.objs.clear()
        self.world.send_packet.reset_mock()
        again = self.query("123", "45", "123")
        self.assertEqual([row["quest"] for row in again], [123, 45])
        self.assertEqual(again[0]["targets"][0]["visible"], [])
        self.world.send_packet.assert_called_once_with(0x1DAE, turnins.request([123, 45]))

    def test_missing_reply_does_not_reuse_a_previous_or_unrelated_query(self):
        self.discovery.turnins = {123: [("unit", 240)]}
        with self.assertRaisesRegex(ValueError, "reply not received"):
            self.query("123")
        self.world.send_packet.side_effect = lambda *_: self.discovery.receive(
            turnins.REPLY, ByteReader(reply((777, [123]))))
        with self.assertRaisesRegex(ValueError, "reply not received"):
            self.query("123")
