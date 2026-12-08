import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay.whispers import Whispers, decode_notice


def message(kind, guid, text, language=0):
    return {"type": kind, "sender_guid": guid, "message": text, "lang": language}


class WhisperTests(unittest.TestCase):
    def setUp(self):
        self.whispers = Whispers()
        self.world = SimpleNamespace(
            emit=Mock(),
            send_chat=Mock(),
            query_player_name=Mock(),
            social=SimpleNamespace(names={21: "Aldric", 22: "Bard"}, resolve_names=Mock()),
            play=SimpleNamespace(_wait=lambda predicate, timeout: predicate()),
        )

    def test_name_notice_contains_utf8_length_and_zero_terminator(self):
        name = "\u73a9\u5bb6".encode("utf-8")
        bits = BitWriter()
        bits.bits(len(name), 9)
        payload = bits.flush() + name + bytes(1)
        self.assertEqual(decode_notice(0x1082, ByteReader(payload)), ("not_found", name.decode("utf-8")))
        with self.assertRaises(ValueError):
            decode_notice(0x1082, ByteReader(payload[:-1]))
        with self.assertRaises(ValueError):
            decode_notice(0x061A, ByteReader(payload[:-1] + b"!"))

    def test_confirmation_requires_new_echo_from_the_intended_recipient(self):
        self.whispers.receive_message(self.world, message(9, 21, "Hello"))

        def wrong_echo(*args, **kwargs):
            self.whispers.receive_message(self.world, message(9, 22, "Hello"))

        self.world.send_chat.side_effect = wrong_echo
        self.whispers.send(self.world, "Aldric", "Hello")
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]), {
            "status": "unconfirmed", "target": "Aldric",
        })

        def expected_echo(*args, **kwargs):
            self.whispers.receive_message(self.world, message(9, 21, "Hello"))

        self.world.send_chat.side_effect = expected_echo
        self.whispers.send(self.world, "Aldric", "Hello")
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]), {
            "status": "confirmed", "target": "Aldric", "guid": "21", "message_id": 3,
        })

    def test_reply_keeps_latest_incoming_player_and_preserves_message_text(self):
        self.whispers.receive_message(self.world, message(7, 21, "Hello"))
        self.whispers.receive_message(self.world, message(9, 22, "Previous sent message"))
        self.whispers.receive_message(self.world, message(7, 22, "Addon data", language=255))
        self.whispers.execute(self.world, "reply", "reply I'm  here")
        self.world.send_chat.assert_called_once_with("whisper", "I'm  here", target="Aldric")
        self.assertEqual(len(self.whispers.messages), 2)

    def test_utf8_message_that_exceeds_wire_limit_is_rejected_before_sending(self):
        with self.assertRaisesRegex(ValueError, "255 UTF-8 bytes"):
            self.whispers.send(self.world, "Aldric", "\u4f60" * 86)
        self.world.send_chat.assert_not_called()
