import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, CMSG_CAST_SPELL, WorldClient
from wowcli.gameplay.casting import CastConfirmation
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
        talents.execute(world, BitWriter, 1, 2, "talent-learn", ["16035"])
        world.send_packet.assert_called_once_with(0x02A7, bytes.fromhex("00 00 02 a3 3e"))
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "learned")

        talents.execute(world, BitWriter, 1, 2, "talent-learn", ["16035"])
        world.send_packet.assert_called_once()
        self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["status"], "already_selected")

    def test_remove_talent_carries_an_index_without_a_glyph_target(self):
        world = Mock()
        WorldClient.cast(world, 113873, glyph_index=16035, sequence=9)
        op, data = world.send_packet.call_args.args
        self.assertEqual(op, CMSG_CAST_SPELL)
        reader = ByteReader(data)
        reader.read_bits(9)
        self.assertEqual(reader.read_bit(), 1)  # No target mask
        reader.read_bit()
        self.assertEqual(reader.read_bit(), 0)  # Index supplied
        reader.read_bits(19)
        self.assertEqual(data[reader.pos:], struct.pack("<BII", 9, 113873, 16035))
        for spell, index in ((113873, 0), (113873, 65536), (111621, 16035)):
            with self.assertRaises(ValueError):
                WorldClient.cast(world, spell, glyph_index=index)


class UnlearnTalentTests(unittest.TestCase):
    def layout(self, ids=(16035, 16036), group=0):
        return talents.TalentLayout(group, (
            talents.TalentGroup(71, ids, (0,) * 6),
            talents.TalentGroup(73, (15775,), (0,) * 6),
        ))

    def setUp(self):
        self.count = 2
        self.level = 90
        self.play = SimpleNamespace(
            me=lambda: SimpleNamespace(u32=lambda field: self.level),
            talent_layout=self.layout(), spellbook_seen=True,
            known_spells=set(talents.UNLEARN_SPELLS), item_count=lambda item: self.count,
            is_dead=lambda: False, in_combat=lambda: False, vehicle=None, on_taxi=lambda: False,
            pending_worldport=None, _wait=lambda predicate, timeout: predicate(),
        )
        catalog = SimpleNamespace(lookup=lambda *_: None, spell_materials=lambda spell: [
            {"item_id": 79249, "required_count": 1}])
        self.world = SimpleNamespace(play=self.play, cast=Mock(), emit=Mock(), client_catalog=catalog,
                                     wild_battle=SimpleNamespace(active=False), casts=CastConfirmation())

    def invoke(self, *args):
        talents.execute(self.world, BitWriter, 1, 2, "talent-unlearn", args)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_require_a_selected_talent_material_and_confirmation(self):
        for args in ((), ("0",), ("16035", "yes"), ("16035", "confirm=1", "extra")):
            with self.assertRaises(ValueError):
                self.invoke(*args)
        self.assertEqual(self.invoke("15775", "confirm=1")["status"], "not_selected")
        for self.level, spell in ((80, 127650), (81, 127649), (85, 127649), (86, 113873)):
            result = self.invoke("16035")
            self.assertEqual((result["status"], result["spell_id"]), ("confirmation_required", spell))
        self.count = 0
        self.assertEqual(self.invoke("16035", "confirm=1")["status"], "missing_material")
        self.world.cast.assert_not_called()

    def test_a_spell_or_wrong_layout_does_not_prove_removal(self):
        for layout, spent in ((self.layout((16036,)), 0), (self.layout((), 0), 1), (self.layout(group=1), 1)):
            self.count = 2
            self.play.talent_layout = self.layout()

            def reply(*args, **kwargs):
                self.play.talent_layout = layout
                self.count -= spent

            self.world.cast.side_effect = reply
            self.assertEqual(self.invoke("16035", "confirm=1")["status"], "unconfirmed")

    def test_wait_for_the_other_talent_and_consumption(self):
        def reply(spell, *, sequence, glyph_index):
            self.assertEqual((spell, glyph_index), (113873, 16035))
            self.play.talent_layout = self.layout((16036,))
            self.count -= 1

        self.world.cast.side_effect = reply
        result = self.invoke("16035", "confirm=1")
        self.assertEqual((result["status"], result["consumed"], result["remaining"]), ("unlearned", 1, 1))
        self.assertEqual(self.invoke("16035", "confirm=1")["status"], "not_selected")
        self.world.cast.assert_called_once()
