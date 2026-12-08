import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, PlayState
from wowcli.gameplay import quest_sharing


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
        invite = quest_sharing.decode_invitation(ByteReader(wire))
        self.assertEqual(invite, {"quest": 333, "title": "Test", "sender_guid": "17", "giver_guid": "8192"})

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
