import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import ByteReader, run_verb
from wowcli.gameplay import emotes


SENDER = 0x0807060504030201
TARGET = 0xF130045678000013
SALUTE = bytes.fromhex("fd bf 09 04 f0 07 02 4e000000 06 12 79 03 31 00 05 05 57 02000000")
WAVE = bytes.fromhex("a9 33 09 04 07 02 65000000 06 03 00 05 00000000")
SALUTE_REQUEST = bytes.fromhex("4e00000000000000 ed 12 05 57 79 f0 31")


class TextEmoteTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(
            char_guid=SENDER, emotes=emotes.Emotes(), emit=Mock(), send_packet=Mock(),
            client_catalog=SimpleNamespace(emote_names=lambda: {78: "salute", 101: "wave"}),
            play=SimpleNamespace(),
        )

    def result(self, event):
        call = self.world.emit.call_args
        self.assertEqual(call.args, (event,))
        return json.loads(call.kwargs["data"])

    def test_broadcast_has_separate_sender_and_target(self):
        self.assertEqual(emotes.decode_broadcast(ByteReader(SALUTE)), (SENDER, TARGET, 78, 2))
        self.assertEqual(emotes.decode_broadcast(ByteReader(WAVE)), (SENDER, 0, 101, 0))
        with self.assertRaises((ValueError, IndexError, struct.error)):
            emotes.decode_broadcast(ByteReader(SALUTE[:-1]))

    def test_named_gesture_and_server_confirmation(self):
        def wait(predicate, timeout):
            self.assertFalse(predicate())
            self.world.emotes.receive(self.world, ByteReader(SALUTE))
            return predicate()

        self.world.play._wait = wait
        run_verb(self.world, None, f"emote /SALUTE {TARGET}", strict=True)
        self.world.send_packet.assert_called_once_with(emotes.SEND, SALUTE_REQUEST)
        result = self.result("emote_result")
        self.assertEqual((result["status"], result["target_guid"], result["name"]),
                         ("confirmed", str(TARGET), "salute"))

    def test_different_target_and_other_players_are_distinguished(self):
        def wait(predicate, timeout):
            self.world.char_guid = TARGET
            self.world.emotes.receive(self.world, ByteReader(WAVE))
            self.assertEqual(self.result("emote_observed")["sender_guid"], str(SENDER))
            self.assertFalse(predicate())
            self.world.char_guid = SENDER
            self.world.emotes.receive(self.world, ByteReader(WAVE))
            return predicate()

        self.world.play._wait = wait
        run_verb(self.world, None, f"emote 101 {TARGET}", strict=True)
        result = self.result("emote_result")
        self.assertEqual(result["status"], "target_unconfirmed")
        self.assertEqual(result["requested_target_guid"], str(TARGET))
        self.assertIsNone(result["target_guid"])

    def test_numeric_emote_without_data_and_no_echo(self):
        self.world.client_catalog.emote_names = Mock(side_effect=FileNotFoundError)
        self.world.play._wait = lambda predicate, timeout: predicate()
        run_verb(self.world, None, "emotes 101", strict=True)
        self.assertEqual(self.result("emotes"), {"available": False, "emotes": []})
        with self.assertRaisesRegex(ValueError, "EmotesText.dbc"):
            run_verb(self.world, None, "emote wave", strict=True)
        run_verb(self.world, None, "emote 101", strict=True)
        self.world.send_packet.assert_called_once_with(emotes.SEND, struct.pack("<IIB", 101, 0, 0))
        self.assertEqual(self.result("emote_result")["status"], "unconfirmed")
