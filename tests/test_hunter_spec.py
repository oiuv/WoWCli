import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay.pets.hunter import HunterPets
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

    def test_switch_confirms_matching_owner_and_selection(self):
        def change_bar(*_):
            self.play.control_bar = ControlBar(self.guid, (), 0, 81)

        self.world.send_packet.side_effect = change_bar
        result = self.command("hunter-spec tenacity")
        self.assertEqual((result["status"], result["previous"]), ("changed", "ferocity"))
        self.assertEqual(result["pet"]["specialization"], "tenacity")
        self.assertEqual(result["pet"]["pet_id"], 52)
        self.assertEqual(self.command("hunter-spec cunning")["status"], "unconfirmed")
