import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import ByteReader, run_verb
from wowcli.gameplay import channels


def notice(code, name, tail=b""):
    return ByteReader(bytes([code]) + name.encode() + b"\0" + tail)


class ChannelTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(char_name="Tester", char_guid=17, channels=channels.ChatChannels(),
                                     emit=Mock(), send_packet=Mock(), join_channel=Mock(), send_channel_chat=Mock(),
                                     social=SimpleNamespace(names={18: "Other"}), play=SimpleNamespace())
        self.session = self.world.channels

    def result(self, event):
        call = self.world.emit.call_args
        self.assertEqual(call.args, (event,))
        return json.loads(call.kwargs["data"])

    def test_join_uses_server_display_name_and_zone_replacement(self):
        def wait(predicate, _):
            self.assertFalse(predicate())
            self.session.receive_notice(self.world, notice(2, "General - Goldshire", struct.pack("<BII", 24, 1, 0)))
            return predicate()

        self.world.play._wait = wait
        run_verb(self.world, None, "join-channel General 1", strict=True)
        self.world.join_channel.assert_called_once_with("General", 1)
        self.assertEqual(self.result("channel_result")["channel"], "General - Goldshire")

        self.session.receive_notice(self.world, notice(2, "General - Stormwind", struct.pack("<BII", 24, 1, 0)))
        run_verb(self.world, None, "channels", strict=True)
        self.assertEqual(self.result("channels")["channels"],
                         [{"channel": "General - Stormwind", "channel_id": 1, "flags": 24}])
        self.session.receive_notice(self.world, notice(0x12, "General - Stormwind", struct.pack("<QQ", 17, 18)))
        self.assertEqual(self.session.joined, {})

    def test_member_response_decodes_realm_id_and_exact_row_count(self):
        packet = b"\1Test Room\0\1" + struct.pack("<IQIBQIB", 2, 17, 0, 3, 18, 6, 0)
        with self.assertRaisesRegex(ValueError, "length"):
            channels.decode_members(ByteReader(packet[:-1]))

        def wait(predicate, _):
            self.assertFalse(predicate())
            self.session.receive_members(ByteReader(packet))
            return predicate()

        self.world.play._wait = wait
        run_verb(self.world, None, 'channel-members "Test Room"', strict=True)
        self.world.send_packet.assert_called_once_with(channels.REQUEST_MEMBERS, b"\x12Test Room")
        result = self.result("channel_members")
        self.assertEqual(result["status"], "confirmed")
        self.assertEqual(result["members"], [{"guid": "17", "name": "Tester", "realm_id": 0, "flags": 3},
                                             {"guid": "18", "name": "Other", "realm_id": 6, "flags": 0}])

    def test_message_ack_requires_current_sender_channel_and_text(self):
        text = "It's  ready."

        def receive(guid, name):
            self.session.receive_message(self.world, {"type": 17, "lang": 0, "channel_name": name,
                                                       "sender_guid": guid, "message": text, "sender_name": ""})

        receive(17, "Test Room")

        def wait(predicate, _):
            self.assertFalse(predicate())
            receive(18, "Test Room")
            self.assertFalse(predicate())
            receive(17, "Different Room")
            self.assertFalse(predicate())
            receive(17, "Test Room")
            return predicate()

        self.world.play._wait = wait
        run_verb(self.world, None, 'channel-say "Test Room" ' + text, strict=True)
        self.world.send_channel_chat.assert_called_once_with("Test Room", text)
        self.assertEqual(self.result("channel_result")["status"], "confirmed")
        run_verb(self.world, None, 'channel-history "Test Room"', strict=True)
        self.assertEqual([row["direction"] for row in self.result("channel_history")["messages"]],
                         ["sent", "received", "sent"])

    def test_leave_removes_membership_after_realm_acknowledgement(self):
        self.session.receive_notice(self.world, notice(2, "Test", struct.pack("<BII", 1, 0, 0)))

        def wait(predicate, _):
            self.assertIn("test", self.session.joined)
            self.session.receive_notice(self.world, notice(3, "Test", struct.pack("<IB", 0, 0)))
            return predicate()

        self.world.play._wait = wait
        run_verb(self.world, None, "leave-channel Test", strict=True)
        self.world.send_packet.assert_called_once_with(channels.LEAVE, bytes(4) + b"\x08Test")
        self.assertEqual(self.result("channel_result")["status"], "left")
        self.assertEqual(self.session.joined, {})
