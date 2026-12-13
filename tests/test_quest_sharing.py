import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, PlayState
from wowcli.gameplay import quest_dialog, quest_sharing


class QuestSharingTests(unittest.TestCase):
    def test_shared_details_keeps_the_divider_and_receiving_player_distinct(self):
        header = [0] * 71
        header[22] = 333
        bits = BitWriter()
        bits.bits(0, 1)
        bits.bit(1)  # giver byte 1
        bits.bits(0, 8)
        bits.bit(0)  # giver byte 2
        bits.bits(0, 10)
        bits.bit(0)  # area trigger
        bits.bit(0)  # sender byte 2
        bits.bits(4, 9)
        bits.bits(1, 21)
        bits.bit(1)  # sender byte 0
        bits.bits(0, 2)
        bits.bits(0, 8)
        bits.bits(0, 3)
        bits.bit(0)  # startQuestCheat
        bits.bits(0, 4)
        bits.bits(0, 10)
        bits.bit(1)  # auto-launched
        bits.bits(0, 2)
        bits.bits(0, 12 + 22)
        bits.bits(1, 20)
        bits.bits(0, 12)
        wire = struct.pack("<71I", *header) + bits.flush() + b"\x10Test" + bytes(13 + 8) + b"\x21"
        sharing = quest_sharing.QuestSharing()
        world = SimpleNamespace(char_guid=8192, quest_sharing=sharing, party=SimpleNamespace(group=None), emit=Mock())
        play = SimpleNamespace(w=world, quest_details=None)
        self.assertIsNone(quest_dialog.receive(play, ByteReader(wire)))
        self.assertIsNone(play.quest_details)
        invite = sharing.invitation
        self.assertEqual((invite["quest"], invite["title"], invite["sender_guid"], invite["giver_guid"]),
                         (333, "Test", "17", "8192"))
        world.emit.assert_called_once()
        self.assertEqual(world.emit.call_args.args, ("quest_share_invitation",))

    def test_automatic_party_invitation_uses_quest_confirmation_and_log(self):
        title = "Caravan \u5546\u961f".encode()
        bits = BitWriter()
        bits.bits(0b10000100, 8)  # sender bytes 0 and 6
        bits.bits(len(title), 10)
        bits.bit(1)  # sender byte 7
        wire = bits.flush() + b"\x11" + title + b"\x10\x06" + struct.pack("<I", 13975)
        guid = str(0x0710000000000011)
        party = SimpleNamespace(group={"members": [{"guid": guid, "name": "Aren"}]})
        active = {}
        state = quest_sharing.QuestSharing()
        world = SimpleNamespace(emit=Mock(), party=party, send_packet=Mock(), quest_accept=Mock())

        def wait(check, _timeout):
            self.assertFalse(check())
            active[13975] = {}
            return check()

        world.play = SimpleNamespace(quest_log=lambda: active, _wait=wait)
        state.receive_party(world, ByteReader(wire))
        state.execute(world, "quest-share-state", [])
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["invitation"],
                         {"quest": 13975, "title": title.decode(), "sender": "Aren", "sender_guid": guid,
                          "giver_guid": None, "source": "party_accept"})
        with self.assertRaisesRegex(ValueError, "different quest"):
            state.execute(world, "quest-share-accept", ["5041"])
        state.execute(world, "quest-share-accept", ["13975"])
        world.send_packet.assert_called_once_with(0x124B, struct.pack("<I", 13975))
        world.quest_accept.assert_not_called()
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "accepted")
        self.assertIsNone(state.invitation)

    def test_invalid_party_invitation_clears_prior_sender(self):
        state = quest_sharing.QuestSharing()
        state.invitation = {"quest": 333}
        for wire in (bytes(7), bytes.fromhex("8000001000000000"), bytes.fromhex("800000104d010000ff")):
            with self.assertRaises(ValueError):
                state.receive_party(Mock(), ByteReader(wire))
            self.assertIsNone(state.invitation)

    def test_party_member_must_still_be_in_group(self):
        state = quest_sharing.QuestSharing()
        state.invitation = {"quest": 13975, "source": "party_accept", "sender_guid": "17"}
        world = Mock()
        world.party.group = None
        world.play.quest_log.return_value = {}
        with self.assertRaisesRegex(ValueError, "group"):
            state.respond(world, None, True)
        world.send_packet.assert_not_called()
        self.assertIsNone(state.invitation)

    def test_result_reports_the_wire_member_and_status(self):
        wire = bytes.fromhex("cf03233206104554")
        response = quest_sharing.decode_result(ByteReader(wire))
        self.assertEqual(response, {"member_guid": str(0x0711220033440055), "code": 3, "status": "declined"})

    def test_accept_uses_invitation_sender_and_waits_for_log(self):
        quest = 333
        state = quest_sharing.QuestSharing()
        state.invitation = {"quest": quest, "sender_guid": "17"}
        active = {}

        def wait(check, *_):
            self.assertFalse(check())
            active[quest] = {}
            return check()

        player = SimpleNamespace(quest_log=lambda: active, _wait=wait)
        world = SimpleNamespace(play=player, quest_accept=Mock(), emit=Mock())
        with self.assertRaisesRegex(ValueError, "different quest"):
            state.respond(world, quest + 1, accept=True)
        world.quest_accept.assert_not_called()

        state.respond(world, quest, accept=True)

        world.quest_accept.assert_called_once_with(quest, 17)
        event, = world.emit.call_args.args
        self.assertEqual(event, "quest_share_response")
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "accepted")
        self.assertIsNone(state.invitation)

    def test_decline_packs_exact_quest_and_invitation_sender(self):
        state = quest_sharing.QuestSharing()
        state.invitation = {"quest": 333, "sender_guid": "17"}
        world = SimpleNamespace(emit=Mock(), send_packet=Mock())
        world.play = PlayState(world)
        world.play.quest_log = dict

        state.respond(world, None, accept=False)

        world.send_packet.assert_called_once_with(quest_sharing.SEND_PUSH_RESULT,
                                                  struct.pack("<IB", 333, 3) + b"\x20\x10")
        self.assertIsNone(state.invitation)
