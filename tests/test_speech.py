import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import command_help
from wowcli.cli import WorldClient, run_verb
from wowcli.gameplay import speech


class SpeechTests(unittest.TestCase):
    def setUp(self):
        self.world = world = WorldClient.__new__(WorldClient)
        world.char_guid = 71
        world.language = 7
        world.speech = speech.Speech()
        world.send_packet = Mock()
        world.emit = Mock()
        world.play = SimpleNamespace(_wait=lambda check, timeout: check())

    def send(self, line):
        run_verb(self.world, None, line, strict=True)
        call = self.world.emit.call_args
        self.assertEqual(call.args, ("speech_result",))
        return json.loads(call.kwargs["data"])

    def test_action_keeps_spacing_and_encodes_only_length_and_text(self):
        text = "unfolds  a map of 艾泽拉斯"
        payload = text.encode("utf-8")

        def wait(check, timeout):
            self.assertFalse(check())
            for sender, kind, body in [(72, 10, text), (71, 6, text), (71, 10, text + ".")]:
                self.world.speech.receive_message({"sender_guid": sender, "type": kind, "message": body})
                self.assertFalse(check())
            self.world.speech.receive_message({"sender_guid": 71, "type": 10, "message": text})
            self.assertTrue(check())
            return True

        self.world.play._wait = wait
        self.assertEqual(self.send("me " + text), {"action": "me", "text": text, "status": "confirmed"})
        self.world.send_packet.assert_called_once_with(0x103E, bytes([len(payload)]) + payload)

    def test_yell_uses_language_and_ignores_old_echoes(self):
        text = "风" * 85
        packet = {"sender_guid": 71, "type": 6, "message": text}
        self.world.speech.receive_message(packet)
        self.assertEqual(self.send("yell " + text)["status"], "unconfirmed")
        self.world.send_packet.assert_called_once_with(0x04AA, struct.pack("<IB", 7, 255) + text.encode())
        self.assertIsNone(self.world.speech.pending)
        self.world.play._wait = lambda check, timeout: self.world.speech.receive_message(packet)
        self.assertEqual(self.send("yell " + text)["status"], "confirmed")

    def test_invalid_speech_does_not_send_or_call_server_commands(self):
        for verb in ("yell", "me"):
            for value in ("", "  ", "风" * 86, "a\0b", "a\nb", "a\rb", " .help", "!help"):
                with self.subTest(verb=verb, value=value), self.assertRaises(ValueError):
                    self.send(verb + " " + value)
            self.assertEqual(command_help.lookup([verb])["guides"], ["docs/social/contacts.md"])
        self.world.send_packet.assert_not_called()

    def test_disconnect_clears_pending_confirmation(self):
        self.world.send_packet.side_effect = ConnectionError("lost")
        with self.assertRaises(ConnectionError):
            self.send("me looks around")
        self.assertIsNone(self.world.speech.pending)

    def test_existing_say_keeps_language_and_chat_sent(self):
        run_verb(self.world, None, "say Hello", strict=True)
        self.world.send_packet.assert_called_once_with(0x0A9A, struct.pack("<IB", 7, 5) + b"Hello")
        self.assertEqual(self.world.emit.call_args.args, ("chat_sent",))
