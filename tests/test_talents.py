import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import talents


class TalentTests(unittest.TestCase):
    def test_decodes_groups_in_order(self):
        body = (
            bytes.fromhex("01 000040000040000100")
            + struct.pack("<7HI", 201, 0, 202, 0, 0, 0, 15774, 71)
            + struct.pack("<8HI", 0, 0, 0, 0, 0, 0, 15775, 15758, 73)
        )
        layout = talents.parse_talents(body, ByteReader)
        self.assertEqual(layout.active_group, 1)
        self.assertEqual(layout.selected, (15775, 15758))
        self.assertEqual(layout.groups[0].glyph_ids, (201, 0, 202, 0, 0, 0))
        self.assertEqual(layout.groups[0].specialization_id, 71)
        self.assertEqual(layout.groups[1].specialization_id, 73)
        with self.assertRaisesRegex(ValueError, "payload size"):
            talents.parse_talents(body[:-2], ByteReader)

    def test_snapshot_marks_group_choices_and_locked_tiers(self):
        layout = talents.TalentLayout(0, (talents.TalentGroup(71, (15775,), (0,) * 6),))
        choices = [
            {"talent_id": 15775, "tier": 1},
            {"talent_id": 15774, "tier": 1},
            {"talent_id": 15758, "tier": 2},
            {"talent_id": 15759, "tier": 4},
        ]
        snapshot = talents.snapshot(layout, choices, {71: "Arms"}, 2)
        self.assertEqual(snapshot["groups"][0]["specialization_name"], "Arms")
        self.assertEqual(snapshot["groups"][0]["selected_talent_ids"], [15775])
        self.assertEqual([choice["status"] for choice in snapshot["choices"]],
                         ["selected", "tier_occupied", "available", "locked"])

    def test_learning_waits_for_talent_state_and_avoids_resending(self):
        layout = talents.TalentLayout(0, (talents.TalentGroup(71, (), (0,) * 6),))
        world = SimpleNamespace(
            play=SimpleNamespace(
                talent_layout=layout, char_class=1,
                me=lambda: SimpleNamespace(u32=lambda field: 1),
            ),
            client_catalog=SimpleNamespace(talent_choices=lambda _: [{"talent_id": 16035, "tier": 1}]),
            send_packet=Mock(),
            emit=Mock(),
        )

        def confirm(predicate, timeout):
            self.assertFalse(predicate())
            world.play.talent_layout = talents.TalentLayout(0, (
                talents.TalentGroup(71, (16035,), (0,) * 6),
            ))
            return predicate()

        world.play._wait = confirm
        talents.execute(world, BitWriter, 1, "talent-learn", ["16035"])
        world.send_packet.assert_called_once_with(0x02A7, bytes.fromhex("00 00 02 a3 3e"))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "learned")

        talents.execute(world, BitWriter, 1, "talent-learn", ["16035"])
        world.send_packet.assert_called_once()
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "already_selected")
