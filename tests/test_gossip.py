import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import dialogue_text, gossip


GUID = 0xF130000044002202


class GossipTests(unittest.TestCase):
    def test_mailbox_window_requires_the_current_speaker(self):
        conversation = gossip.Conversation()
        conversation.source_guid = GUID
        conversation.response = {}
        conversation.receive_window(gossip.SHOW_MAILBOX, bytes(7))
        conversation.receive_window(gossip.SHOW_MAILBOX, (GUID + 1).to_bytes(8, "little"))
        self.assertFalse(conversation.response)
        conversation.receive_window(gossip.SHOW_MAILBOX, GUID.to_bytes(8, "little"))
        self.assertEqual(conversation.response, {"window": "mailbox"})

    def test_menu_contains_quest_and_priced_coded_option(self):
        title = "\u4efb\u52a1".encode()
        prompt = b"Pay?"
        text = b"|cFF0008E8Open|r"
        parts = GUID.to_bytes(8, "little")
        bits = BitWriter()
        bits.bits(1, 19)
        bits.bit(1)
        bits.bits(len(title), 9)
        for index in (5, 7, 4, 0):
            bits.bit(parts[index] != 0)
        bits.bits(1, 20)
        for index in (6, 2):
            bits.bit(parts[index] != 0)
        bits.bits(len(prompt), 12)
        bits.bits(len(text), 12)
        for index in (3, 1):
            bits.bit(parts[index] != 0)

        def seq(order):
            return bytes(parts[index] ^ 1 for index in order if parts[index])

        payload = (bits.flush() + title + struct.pack("<Ii3I", 3, -1, 2, 123, 4)
                   + seq((1, 0)) + struct.pack("<I", 520) + prompt + struct.pack("<IB", 7, 1)
                   + text + bytes([9]) + seq((5, 3)) + struct.pack("<I", 400)
                   + seq((2, 6, 4)) + bytes(4) + seq((7,)) + struct.pack("<I", 101))
        menu = gossip.decode_menu(ByteReader(payload))
        self.assertEqual((menu["guid"], menu["menu"], menu["text"]), (GUID, 400, 101))
        self.assertEqual(menu["options"], [
            {"id": 7, "text": "Open", "money": 520, "box": "Pay?", "icon": 9, "coded": True},
        ])
        self.assertEqual(menu["quests"][0], {
            "id": 123, "title": title.decode(), "level": -1, "icon": 2,
            "repeatable": True, "flags": 3, "flags_ex": 4,
        })

    def test_npc_dialogue_id_and_hotfix_text_use_wire_lengths(self):
        update = struct.pack("<2I8f8IB", 101, 64, 1.0, *[0.0] * 7, 1234, *[0] * 7, 0x80)
        self.assertEqual(dialogue_text.decode_npc_text(ByteReader(update)), (101, [(1234, 1.0)]))
        string = "\u4f60\u597d".encode()
        data = struct.pack("<IIH", 1234, 0, len(string)) + string + bytes(3 + 36)
        reply = struct.pack("<4I", 1234, 999, dialogue_text.BROADCAST_TEXT_HASH, len(data)) + data
        self.assertEqual(dialogue_text.decode_hotfix(ByteReader(reply)), (1234, [string.decode(), ""]))

    def test_current_menu_required_and_choice_observes_close(self):
        dialogue = gossip.Conversation()
        world = SimpleNamespace(gossip=None, emit=Mock(), pump=Mock(),
                                play=SimpleNamespace(objs={}, _wait=lambda done, timeout: done()))
        world.gossip_select = Mock(side_effect=lambda *args: dialogue.receive_close(world))
        dialogue.receive_menu(world, {"guid": GUID, "menu": 5, "text": 0, "quests": [],
                                      "options": [{"id": 7, "text": "Done", "coded": False}]})
        with self.assertRaisesRegex(ValueError, "menu changed"):
            dialogue.execute(world, BitWriter, None, "gossip-choose", "gossip-choose 7 revision=0")
        world.gossip_select.assert_not_called()
        dialogue.execute(world, BitWriter, None, "gossip-choose", "gossip-choose 7 revision=1")
        world.gossip_select.assert_called_once_with(7, GUID, 5, "")
        self.assertIsNone(world.gossip)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["option_id"]), ("closed", 7))
