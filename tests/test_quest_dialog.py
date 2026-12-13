"""The live quest dialog and party invites share one 18414 packet format."""

import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import quest_dialog, quest_sharing
from wowcli.packet import BitWriter, ByteReader


def packet():
    fields = [0] * 71
    fields[22] = 123
    fields[11], fields[62] = 2, 1
    fields[17], fields[67], fields[24] = 101, 2, 59
    fields[52], fields[26], fields[14] = 102, 1, 60
    fields[56], fields[58], fields[49] = 103, 3, 61
    fields[7], fields[8], fields[57] = 16, 4, 0xFFFFFFFE
    fields[30:33] = [72, 12, 72]
    bits = BitWriter()
    for value, width in ((0, 1), (0, 1), (2, 8), (0, 1), (3, 10), (0, 1), (0, 1),
                         (6, 9), (1, 21), (0, 1), (0, 2), (1, 8), (0, 1), (0, 1), (1, 1),
                         (0, 1), (0, 1), (0, 3), (4, 10), (1, 1), (0, 1), (1, 1),
                         (5, 12), (0, 22), (1, 20), (2, 12)):
        bits.bits(value, width)
    body = b"Aback" + "\u4efb\u52a1".encode() + b"Doask" + struct.pack("<BIiI", 1, 501, 3, 700)
    body += b"XYStory" + bytes((0xF0 ^ 1, 9 ^ 1)) + struct.pack("<II", 250, 6)
    return struct.pack("<71I", *fields) + bits.flush() + body


class DialogTests(unittest.TestCase):
    def test_localized_text_objectives_rewards_and_guid(self):
        row = quest_dialog.decode(ByteReader(packet()))
        self.assertEqual((row["giver_guid"], row["sender_guid"]), (str(0xF000000000000009), None))
        self.assertEqual((row["quest"], row["title"], row["summary"], row["description"]),
                         (123, "\u4efb\u52a1", "Do", "Story"))
        self.assertEqual(row["objectives"], [{"id": 501, "type": 1, "amount": 3, "object": 700}])
        self.assertEqual(row["emotes"], [{"delay_ms": 250, "emote_id": 6}])
        self.assertEqual(row["giver_portrait"], {"id": 0, "name": "A", "text": "ask"})
        self.assertEqual(row["turnin_portrait"], {"id": 0, "name": "XY", "text": "back"})
        rewards = row["rewards"]
        self.assertEqual([r["entry"] for r in rewards["choices"]], [101, 102])
        self.assertEqual(rewards["items"], [{"entry": 103, "count": 3, "display_id": 61}])
        self.assertEqual(rewards["currencies"], [{"id": 4, "count": 16}])
        self.assertEqual(rewards["reputations"], [{"faction_id": 72, "override": 12}])
        self.assertEqual(rewards["money"], -2)

    def test_truncated_or_extra_data_cannot_be_mistaken_for_details(self):
        for wire in (b"", packet()[:-1], packet() + b"x"):
            with self.assertRaises(ValueError):
                quest_dialog.decode(ByteReader(wire))

    def setUp(self):
        world = self.world = cli.WorldClient.__new__(cli.WorldClient)
        vars(world).update(emit=Mock(), _action_deadline=None, quest_sharing=quest_sharing.QuestSharing(), pump=Mock())
        self.giver = SimpleNamespace(guid=0xF000000000000009, entry=100, position=lambda: (1, 2, 3))
        self.play = world.play = SimpleNamespace(
            w=world, goto_object=Mock(return_value=self.giver), is_dead=lambda: False, face=Mock(),
            quest_status=Mock(return_value="none"), questgiver_query=Mock(), _wait=lambda check, timeout: check())
        world.quest_accept = Mock()

    def run_dialog(self):
        cli.run_verb(self.world, None, "quest-dialog 100 123 guid=0xf000000000000009 wait=0", strict=True)
        self.world.quest_accept.assert_not_called()
        self.assertIsNone(self.world._action_deadline)
        self.assertEqual(self.world.emit.call_args.args, ("quest_dialog",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_server_auto_accept_does_not_send_an_accept_request(self):
        def receive(*_):
            quest_dialog.receive(self.play, ByteReader(packet()))
            self.play.quest_status.return_value = "incomplete"

        self.play.questgiver_query.side_effect = receive
        result = self.run_dialog()
        self.assertTrue(result["added_to_log"])
        self.assertEqual(result["status"], "details")
        self.assertEqual(result["details"]["giver_guid"], result["requested_guid"])

    def test_stale_dialog_other_giver_and_rejection(self):
        self.play.quest_details = quest_dialog.decode(ByteReader(packet()))
        self.assertEqual(self.run_dialog()["status"], "unconfirmed")
        self.play.questgiver_query.side_effect = lambda *_: setattr(
            self.play, "quest_details", {"quest": 123, "giver_guid": "99"})
        self.assertEqual(self.run_dialog()["status"], "unconfirmed")
        self.play.questgiver_query.side_effect = lambda *_: setattr(self.play, "quest_invalid", (0, 1))
        self.assertEqual(self.run_dialog()["reason"], "low_level")
