import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

from wowcli import cli
from wowcli.gameplay import quests
from wowcli.packet import BitWriter, guid_byte_seq


def full_reply(pairs):
    writer = BitWriter()
    writer.bits(len(pairs), 21)
    body = bytearray()
    for guid, status in pairs:
        for i in (4, 0, 3, 6, 5, 7, 1, 2):
            writer.bit((guid >> (8 * i)) & 255)
        body.extend(guid_byte_seq(guid, (6, 2, 7, 5, 4)))
        body.extend(struct.pack("<I", status))
        body.extend(guid_byte_seq(guid, (1, 3, 0)))
    return writer.flush() + body


class QuestNearbyTests(unittest.TestCase):
    def setUp(self):
        self.cache = quests.QuestDiscovery(None)
        self.world = SimpleNamespace(map_id=1, pos=(0., 0., 0.), emit=Mock(), quest_discovery=self.cache,
                                     send_packet=Mock(), pump=Mock(side_effect=self.answer))
        self.play = self.world.play = SimpleNamespace(w=self.world, objs={}, qg_status={}, _wait=Mock())
        self.pairs = []

    def answer(self, *args, **kwargs):
        cli.PlayState._on_packet(self.play, quests.QUEST_STATUS_REPLY, full_reply(self.pairs))
        return [quests.QUEST_STATUS_REPLY]

    def add(self, guid, entry, distance, status, kind=3):
        actor = self.play.objs[guid] = cli.TrackedObject(guid, kind)
        actor.pos = distance, 0., 0.
        actor.fields[cli.UF_ENTRY] = entry
        self.pairs.append((guid, status))

    def query(self, *args):
        self.cache.execute(self.world, None, "quest-nearby", args)
        self.assertEqual(self.world.emit.call_args.args, ("quest_nearby",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_nearest_turn_in_can_also_offer_quests_and_order_is_unrounded(self):
        guid = 0xF1305678901234AB
        self.add(12, 9796, 2.04, 0x400)
        self.add(guid, 3143, 2.01, 0x404)
        self.add(22, 3145, 1., 0x20)
        self.add(23, 2345, 6., 0x2000)
        data = self.query("status=turn-in", "5", "limit=1")
        self.assertEqual((data["map"], data["matched"], data["status"]), (1, 2, "turn_in"))
        row, = data["givers"]
        self.assertEqual((row["guid"], row["distance"], row["status"]), (str(guid), 2., 0x404))
        self.assertTrue(row["turn_in"] and row["available"])
        self.assertFalse(row["in_progress"])
        self.assertEqual(self.world.send_packet.call_args_list, [
            call(quests.QUEST_STATUS_QUERY, b""), call(quests.CREATURE_QUERY, struct.pack("<I", 3143))])
        self.play._wait.assert_called_once()
        self.assertEqual(self.query("status=available")["givers"], [row])
        self.assertEqual(self.query("status=in-progress")["givers"][0]["entry"], 3145)

    def test_distinct_names_for_object_and_npc_with_same_entry_and_one_wait(self):
        self.add(9, 12, 1., 0x10, kind=5)
        self.add(7, 12, 1., 0x40)
        self.add(6, 12, 2., 0x800)
        self.add(4, 19, 3., 2)
        self.pairs.append((31, 0x100))  # object outside the local view

        def update(ready, timeout):
            self.assertFalse(ready())
            self.cache.creatures[12] = {"name": "Guard"}
            self.cache.game_objects[12] = {"name": "Board"}
            self.assertTrue(ready())

        self.play._wait.side_effect = update
        rows = self.query()["givers"]
        self.assertEqual([(r["guid"], r["name"]) for r in rows], [("7", "Guard"), ("9", "Board"), ("6", "Guard")])
        self.assertEqual([c.args[0] for c in self.world.send_packet.call_args_list],
                         [quests.QUEST_STATUS_QUERY, quests.CREATURE_QUERY, quests.GAME_OBJECT_QUERY])
        self.play._wait.assert_called_once()
        self.assertEqual(self.query("status=available")["givers"], rows[1:])
        self.play._wait.assert_called_once()

    def test_empty_reply_replaces_previous_markers_and_missing_reply_does_not_reuse_them(self):
        self.add(1, 77, 2., 0x100)
        self.assertEqual(self.query()["matched"], 1)
        self.world.pump.side_effect = None
        with self.assertRaisesRegex(ValueError, "reply not received"):
            self.query()
        self.world.pump.side_effect = self.answer
        self.pairs.clear()
        self.assertEqual(self.query()["givers"], [])

    def test_two_byte_empty_count_clears_givers_and_does_not_hide_the_next_reply(self):
        self.add(1, 77, 2., 0x100)
        self.assertEqual(self.query()["matched"], 1)
        self.world.pump.side_effect = lambda *args, **kw: cli.PlayState._on_packet(
            self.play, quests.QUEST_STATUS_REPLY, b"\0\0")
        self.assertEqual(self.query()["givers"], [])
        self.assertEqual(self.play.qg_status, {})
        self.world.pump.side_effect = self.answer
        self.assertEqual(self.query()["matched"], 1)

    def test_other_truncated_counts_do_not_clear_the_previous_markers(self):
        self.add(42, 77, 2., 0x100)
        self.assertEqual(self.query()["matched"], 1)
        previous = self.play.qg_status
        for data in (b"", b"\0", b"\0\1", b"\1\0", full_reply(self.pairs)[:3]):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, "truncated quest giver"):
                cli.PlayState._on_packet(self.play, quests.QUEST_STATUS_REPLY, data)
            self.assertIs(self.play.qg_status, previous)

    def test_filter_errors_do_not_request_data(self):
        for args in [("0",), ("nan",), ("1", "2"), ("status=missing",), ("status=turn_in", "status=available"),
                     ("limit=-2",), ("limit=2", "limit=2"), ("limit=1.2",)]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.query(*args)
        self.world.send_packet.assert_not_called()
