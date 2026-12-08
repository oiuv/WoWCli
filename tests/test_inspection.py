import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import ByteReader
from wowcli.gameplay import inspection


class InspectionTests(unittest.TestCase):
    def test_packet_with_guild_glyph_and_item_modifiers(self):
        # Synthetic packet using the 18414 inspect bit masks and payload order.
        payload = bytes.fromhex("f28400007e000029a00001800000a03513eeff130c00000005000000110000002c000000610000000038000000031900000006352e1600000fccaaf172000f0000001ee7040000000000000a0000003c00000000000000000000005747000000215606")
        row = inspection.decode_reply(ByteReader(payload))
        self.assertEqual(row["guid"], str(0x0700000000123456))
        self.assertEqual(row["guild"], {"guid": str(0x1FF0000000730001), "members": 15,
                                        "experience": 1255, "level": 10})
        self.assertEqual(row["specialization_id"], 71)
        self.assertEqual(row["talent_ids"], [22049])
        self.assertEqual(row["glyph_ids"], [60, 0, 0, 0, 0, 0])
        self.assertEqual(row["equipment"], [
            {"slot": 15, "slot_name": "main-hand", "entry": 25, "random_property_id": -18,
             "suffix_factor": 5678, "creator_guid": str(0x070000001234ABCD),
             "enchantments": [{"enchantment_id": 97, "slot": 0}, {"enchantment_id": 56, "slot": 3}],
             "modifiers": {"reforge": 17, "upgrade": 44}},
        ])

    def test_inspection_requests_only_go_to_players_within_range(self):
        state = inspection.Inspection()
        target = SimpleNamespace(kind="player", guid=53, position=lambda: (29.0, 0.0, 0.0))
        world = SimpleNamespace(resolve_target=Mock(return_value=53), pos=(0.0, 0.0, 0.0), char_guid=12,
                                play=SimpleNamespace(objs={53: target}), send_packet=Mock(), emit=Mock())
        writer = Mock()

        state.execute(world, writer, 16, ["53"])
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "out_of_range")
        world.play.objs.clear()
        state.execute(world, writer, 16, ["53"])
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "unavailable")
        world.send_packet.assert_not_called()
        writer.assert_not_called()
        self.assertIsNone(state.pending)
