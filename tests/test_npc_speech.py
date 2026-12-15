import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli, command_help
from wowcli.gameplay import npc_speech


GUID = (0xF13 << 52) | (1243 << 32) | 7
OTHER = GUID + 1


class NpcSpeechTests(unittest.TestCase):
    def setUp(self):
        w = self.world = cli.WorldClient.__new__(cli.WorldClient)
        w.map_id = 0
        w.play = SimpleNamespace(objs={}, _wait=Mock(side_effect=lambda ready, timeout, step: ready()))
        w.emit = Mock()
        w.npc_speech = npc_speech.SpeechHistory()

    def add(self, kind, text, guid=GUID):
        self.world.npc_speech.receive(self.world, {
            "type": kind, "sender_guid": guid, "sender_name": "Test speaker",
            "receiver_guid": 0, "message": text,
        })

    def command(self, line, event):
        cli.run_verb(self.world, None, line, strict=True)
        call = self.world.emit.call_args
        self.assertEqual(call.args, (event,))
        return json.loads(call.kwargs["data"])

    def test_history_filters_and_keeps_same_entry_spawns_distinct(self):
        self.add(12, "The Gate is ready.")
        self.add(14, "The GATE is ready.", OTHER)
        self.add(1, "The Gate is ready.")
        self.add(16, "The lever moves.")
        self.add(41, "The gate rattles.")
        result = self.command('npc-speech entry=1243 text="the gate" limit=2', 'npc_speech_history')
        self.assertEqual([(x["sequence"], x["kind"]) for x in result["lines"]], [(2, "yell"), (4, "boss-emote")])
        self.assertEqual(result["latest_sequence"], 4)
        first = self.command(f'npc-speech guid={GUID:#x} after=0 limit=1 text="the gate"', 'npc_speech_history')
        row, = first["lines"]
        self.assertEqual((row["sender_guid"], row["entry"], row["text"]), (str(GUID), 1243, "The Gate is ready."))

    def test_wait_defaults_to_fresh_lines_and_returns_first_match(self):
        self.add(42, "Hurry up")
        result = self.command('wait-npc-speech kind=boss-whisper text=hurry timeout=0', 'npc_speech_wait')
        self.assertEqual(result["status"], "timeout")
        self.assertIsNone(result["line"])
        self.world.play._wait.assert_called_once()

        def wait(ready, timeout, step):
            self.assertFalse(ready())
            self.assertEqual(timeout, .6)
            self.add(42, "Hurry up", OTHER)
            self.add(42, "Hurry up")
            self.add(42, "Hurry up again")
            return ready()

        self.world.play._wait.side_effect = wait
        result = self.command(f'wait-npc-speech guid={GUID} kind=boss-whisper timeout=.6', 'npc_speech_wait')
        self.assertEqual((result["status"], result["line"]["sequence"], result["latest_sequence"]), ("matched", 3, 4))

    def test_cursor_supports_catch_up_and_history_is_bounded(self):
        for number in range(105):
            self.add(12, str(number))
        row = self.command('npc-speech after=0 limit=2', 'npc_speech_history')
        self.assertEqual((row["oldest_sequence"], row["latest_sequence"]), (6, 105))
        self.assertEqual([line["sequence"] for line in row["lines"]], [6, 7])
        result = self.command('wait-npc-speech after=104 timeout=0', 'npc_speech_wait')
        self.assertEqual((result["status"], result["line"]["sequence"]), ("matched", 105))

    def test_invalid_options_and_help(self):
        for line in ('npc-speech entry=0', 'npc-speech guid=0', 'npc-speech text=""',
                     'npc-speech limit=1000', 'npc-speech after=1', 'npc-speech kind=player',
                     'npc-speech entry=12 entry=14', 'wait-npc-speech timeout=nan',
                     'wait-npc-speech timeout=-1', 'wait-npc-speech limit=2'):
            with self.subTest(line=line), self.assertRaises(ValueError):
                cli.run_verb(self.world, None, line, strict=True)
        self.world.play._wait.assert_not_called()
        for verb in npc_speech.COMMANDS:
            self.assertEqual(command_help.lookup([verb])["guides"], ["docs/gameplay/gossip.md"])
