import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import character_stats as stats


class PlayedTimeTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(
            char_guid=0x1234, char_name="Arda", emit=Mock(),
            play=SimpleNamespace(me=lambda: object(), player_level=lambda: 42,
                                 _wait=lambda check, timeout: check()), send_packet=Mock())

    def test_session_uses_display_reply_and_returns_whole_seconds(self):
        def reply(opcode, body):
            self.assertEqual((opcode, body), (0x03F6, b"\x01"))
            self.world.played_time_reply = stats.decode_played_time(struct.pack("<IIB", 90001, 62, 1))
        self.world.send_packet.side_effect = reply
        cli.run_verb(self.world, None, "played-time", strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("played_time",))
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]),
                         {"character": "Arda", "guid": "4660", "level": 42, "total_seconds": 90001, "level_seconds": 62})

    def test_no_reuse_of_an_old_counter_or_reply_for_a_different_display_request(self):
        self.world.played_time_reply = (250, 50, 0)
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            stats.played_time(self.world)
        self.world.send_packet.assert_called_once_with(stats.PLAYED_TIME_REQUEST, bytes(1))
        self.world.send_packet.side_effect = lambda *a: setattr(self.world, "played_time_reply", (251, 51, 1))
        with self.assertRaisesRegex(ValueError, "not confirmed"):
            stats.played_time(self.world)

    def test_rejects_malformed_and_out_of_world_requests(self):
        for raw in (bytes(8), bytes(10), bytes(8) + b"\x02"):
            with self.assertRaises(ValueError):
                stats.decode_played_time(raw)
        self.world.play.me = lambda: None
        with self.assertRaisesRegex(ValueError, "character"):
            stats.played_time(self.world)
        with self.assertRaisesRegex(ValueError, "usage"):
            cli.run_verb(self.world, None, "played-time 1", strict=True)
        self.world.send_packet.assert_not_called()
