import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay.pets import actions, hunter
from wowcli.gameplay.pets.hunter import HunterPets
from wowcli.packet import ByteReader
from wowcli.gameplay.control_bar import ControlBar


class HunterSpecTests(unittest.TestCase):
    def setUp(self):
        self.guid = 0x123456789ABCDEF0
        self.me = cli.TrackedObject(1, 4)
        self.me.fields[cli.UF_UNIT_SUMMON] = self.guid & 0xFFFFFFFF
        self.me.fields[cli.UF_UNIT_SUMMON + 1] = self.guid >> 32
        self.pet = cli.TrackedObject(self.guid, 3)
        self.pet.fields.update({cli.UF_UNIT_HEALTH: 10, cli.UF_UNIT_PET_NUMBER: 52})
        self.play = SimpleNamespace(me=lambda: self.me, objs={self.guid: self.pet},
                                    control_bar=ControlBar(self.guid, (), 0, 74),
                                    is_dead=lambda: False, in_combat=lambda: False,
                                    _wait=lambda check, seconds: check())
        self.world = SimpleNamespace(char_class=3, play=self.play, emit=Mock(),
                                     send_packet=Mock(), hunter_pets=HunterPets())

    def command(self, line):
        cli.run_verb(self.world, None, line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_combat_pet_reads_focus_and_target_from_the_summon_only(self):
        self.pet.fields.update({cli.UF_OBJECT_END + 0x017: 2, cli.UF_UNIT_POWER: 65,
                                cli.UF_UNIT_MAX_POWER: 100, cli.UF_UNIT_TARGET: 4,
                                cli.UF_UNIT_TARGET + 1: 0xF1300001})
        self.me.fields[cli.UF_UNIT_POWER] = 90
        result = self.command("combat-pet")
        self.assertEqual(result["target_guid"], str(0xF130000100000004))
        self.assertIsNone(result["distance"])
        self.assertEqual(result["vitals"]["display_resource"], "focus")
        self.assertEqual(result["vitals"]["power_slots"], [65, None, None, None, None])
        self.assertEqual(result["vitals"]["max_power_slots"][0], 100)
        self.pet.fields[cli.UF_UNIT_POWER] = 0
        self.assertEqual(self.command("combat-pet")["vitals"]["power_slots"][0], 0)
        self.play.objs.clear()
        self.assertIsNone(self.command("combat-pet")["vitals"])
        self.me.fields.clear()
        self.assertIsNone(self.command("combat-pet")["target_guid"])
        self.world.send_packet.assert_not_called()

    def test_same_or_blocked_spec_does_not_send(self):
        self.assertEqual(self.command("combat-pet")["specialization_id"], 74)
        self.assertEqual(self.command("hunter-spec")["pet"]["specialization"], "ferocity")
        self.assertEqual(self.command("hunter-spec Ferocity")["status"], "unchanged")
        self.play.in_combat = lambda: True
        self.assertEqual(self.command("hunter-spec tenacity")["status"], "in_combat")
        self.play.in_combat = lambda: False
        self.play.control_bar = ControlBar(6, (), 0, 81)
        self.assertEqual(self.command("hunter-spec cunning")["status"], "unconfirmed")
        self.assertIsNone(self.command("combat-pet")["specialization_id"])
        self.me.fields.clear()
        self.assertEqual(self.command("hunter-spec")["status"], "no_pet")
        self.world.send_packet.assert_not_called()

    def test_only_a_living_hunter_and_pet_can_switch(self):
        for line in ("hunter-spec arms", "hunter-spec ferocity tenacity"):
            with self.assertRaisesRegex(ValueError, "usage"):
                self.command(line)
        self.pet.fields[cli.UF_UNIT_HEALTH] = 0
        with self.assertRaisesRegex(ValueError, "alive"):
            self.command("hunter-spec tenacity")
        self.world.char_class = 1
        with self.assertRaisesRegex(ValueError, "hunter"):
            self.command("hunter-spec")
        self.world.send_packet.assert_not_called()

    def test_updated_bar_must_belong_to_the_selected_pet(self):
        def change_bar(*_):
            self.play.control_bar = ControlBar(7, (), 0, 79)

        self.world.send_packet.side_effect = change_bar
        self.assertEqual(self.command("hunter-spec cunning")["status"], "unconfirmed")
        self.world.send_packet.assert_called_once_with(0x1463, bytes.fromhex("02000000 ff 1357799bf1bd35df"))

    def test_spell_notifications_have_no_inferred_pet_guid(self):
        for opcode, kind in ((0x0282, "learned"), (0x1CAE, "removed")):
            data = bytes.fromhex("00 00 08") + struct.pack("<II", 61684, 2649)
            actions.spell_change(self.world, opcode, ByteReader(data))
            self.assertEqual(self.world.emit.call_args.args, ("pet_spell_change",))
            self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]),
                             {"kind": kind, "spell_ids": [61684, 2649]})
            for bad in (data[:-1], data + b"x", bytes.fromhex("ff ff fc")):
                with self.assertRaises(ValueError):
                    actions.spell_change(self.world, opcode, ByteReader(bad))

    def test_switch_waits_for_the_final_bar_and_reports_only_spell_changes(self):
        self.world.client_catalog = SimpleNamespace(lookup=lambda kind, key: {"name": str(key)},
                                                    spell_passive=lambda spell: False)
        self.play.control_bar = ControlBar(self.guid, (), 0, 74, ((1, 129), (2, 129)))
        self.world.hunter_pets.spec_reply = 81  # Stale confirmation must not end this switch.

        def finish(check, seconds):
            self.play.control_bar = ControlBar(self.guid, (), 0, 81, ((2, 193), (3, 129)))
            self.assertFalse(check())
            self.play.control_bar = ControlBar(self.guid, ((4, 193),), 0, 81, ((2, 193), (3, 129), (4, 193)))
            self.world.hunter_pets.receive(0x060F, ByteReader(struct.pack("<H", 81)))
            self.assertTrue(check())

        self.play._wait = finish
        row = self.command("hunter-spec tenacity")
        self.assertEqual(row["status"], "changed")
        delta = row["spell_changes"]
        self.assertEqual([s["spell_id"] for s in delta["removed"]], [1])
        self.assertEqual([s["spell_id"] for s in delta["learned"]], [3, 4])
        self.assertEqual(delta["learned"][1]["action_slots"], [1])

    def test_missing_or_corrupt_spec_reply_cannot_confirm_the_change_list(self):
        for bad in (b"x", b"xxx"):
            with self.assertRaises(ValueError):
                self.world.hunter_pets.receive(hunter.SPEC_CHANGED, ByteReader(bad))
        self.world.send_packet.side_effect = lambda *_: setattr(self.play, "control_bar", ControlBar(self.guid, (), 0, 81))
        self.assertIsNone(self.command("hunter-spec tenacity")["spell_changes"])

    def test_switch_confirms_matching_owner_and_selection(self):
        def change_bar(*_):
            self.play.control_bar = ControlBar(self.guid, (), 0, 81)

        self.world.send_packet.side_effect = change_bar
        result = self.command("hunter-spec tenacity")
        self.assertEqual((result["status"], result["previous"]), ("changed", "ferocity"))
        self.assertEqual(result["pet"]["specialization"], "tenacity")
        self.assertEqual(result["pet"]["pet_id"], 52)
        self.assertEqual(self.command("hunter-spec cunning")["status"], "unconfirmed")
