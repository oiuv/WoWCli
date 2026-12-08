import json
import struct
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import who


class WhoTests(unittest.TestCase):
    def test_request_filters_use_utf8_wire_lengths(self):
        filters = who.parse('who 玩家 class=1,2 race=1 zone=12,1519 min=5 max=20 guild="A Guild" text=Elwynn')
        body = who.encode_request(BitWriter, filters)
        self.assertEqual(struct.unpack_from("<4I", body), (6, 2, 20, 5))
        reader = ByteReader(body[16:])
        self.assertEqual(reader.read_bits(13), 0)
        self.assertEqual((reader.read_bits(6), reader.read_bits(4), reader.read_bits(9)), (6, 2, 0))
        self.assertEqual((reader.read_bits(7), reader.read_bits(3), reader.read_bits(7)), (7, 1, 6))
        self.assertEqual(reader.read_string(6), b"Elwynn")
        self.assertEqual((reader.read_u32(), reader.read_u32()), (12, 1519))
        self.assertEqual(reader.read_string(6).decode("utf-8"), "玩家")
        self.assertEqual(reader.read_string(7), b"A Guild")
        self.assertEqual(reader.remaining(), 0)

    def test_reply_keeps_player_and_guild_fields_with_packed_guids(self):
        # Synthetic packet with a guild, declined name, and account fields.
        payload = bytes.fromhex("0782d0a2820000000646032a000000062a000000e78ea9e5aeb6027900f172ab01004775696c64020700416100011eaa730114ef050000")
        self.assertEqual(who.decode_reply(ByteReader(payload)), [
            {"guid": str(0x0700000000010203), "name": "玩家", "guild": "Guild",
             "class_id": 2, "race_id": 1, "gender": 1, "level": 20, "zone_id": 1519},
        ])

    def test_cooldown_keeps_query_from_sending_another_packet(self):
        query = who.WhoQuery()
        query.next_request = time.monotonic() + 1
        world = SimpleNamespace(send_packet=Mock(), emit=Mock())
        query.execute(world, BitWriter, "who Aldric")
        world.send_packet.assert_not_called()
        event = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(event["status"], "cooldown")
        self.assertGreater(event["retry_after_seconds"], 0)
