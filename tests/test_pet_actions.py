import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay.control_bar import ControlBar


class PetActionTests(unittest.TestCase):
    def setUp(self):
        self.pet = {"status": "active", "guid": "21", "pet_id": 31, "alive": True}
        self.buttons = ((2, 7), (0, 7), (1, 6), (35290, 129), (2649, 193))
        self.bar = ControlBar(21, self.buttons, 0, 79, ((35290, 129), (2649, 193), (61684, 1)))
        self.play = SimpleNamespace(vehicle=False, controlled_guid=lambda: 21, control_bar=None,
                                    _wait=lambda check, seconds: check())
        names = {35290: "Gore", 2649: "Growl", 61684: "Dash"}
        catalog = SimpleNamespace(lookup=lambda kind, value: {"name": names[value]},
                                  spell_passive=lambda spell: False)
        self.world = SimpleNamespace(play=self.play, send_packet=Mock(), emit=Mock(),
                                     client_catalog=catalog, hunter_pets=Mock())
        self.world.hunter_pets.active.return_value = self.pet
        self.world.send_packet.side_effect = lambda *_: setattr(self.play, "control_bar", self.bar._replace())

    def command(self, line):
        cli.run_verb(self.world, None, line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_spellbook_includes_unassigned_spells_and_autocast_states(self):
        result = self.command("pet-spells")
        self.world.send_packet.assert_called_once_with(0x135B, b"")
        self.assertEqual(result["status"], "ok")
        self.assertEqual([(s["spell_id"], s["autocast"], s["action_slots"]) for s in result["spells"]],
                         [(2649, True, [5]), (35290, False, [4]), (61684, None, [])])
        self.assertEqual(self.command("pet-spells GROw")["spells"][0]["spell_id"], 2649)
        self.assertEqual(self.command("pet-spells 35290")["spells"][0]["name"], "Gore")
        self.assertEqual(self.command("pet-spells missing")["spells"], [])

    def test_missing_catalog_never_loses_a_spell_id(self):
        self.world.client_catalog.lookup = Mock(side_effect=OSError)
        self.world.client_catalog.spell_passive = Mock(side_effect=OSError)
        row = self.command("pet-spells 2649")["spells"][0]
        self.assertEqual((row["spell_id"], row["name"], row["passive"]), (2649, None, None))

    def test_no_pet_or_vehicle_does_not_refresh(self):
        self.play.vehicle = True
        self.assertEqual(self.command("pet-spells")["status"], "not_controlled")
        self.pet["status"] = "none"
        self.assertEqual(self.command("pet-spells")["status"], "no_pet")
        self.world.send_packet.assert_not_called()

    def test_rejects_a_stale_or_different_pet_bar(self):
        self.play.control_bar = self.bar
        self.world.send_packet.side_effect = None
        self.assertEqual(self.command("pet-spells")["status"], "unconfirmed")
        self.world.send_packet.side_effect = lambda *_: setattr(self.play, "control_bar", self.bar._replace(owner=99))
        result = self.command("pet-spells")
        self.assertEqual((result["status"], result["spells"]), ("unconfirmed", []))

    def test_autocast_confirms_a_fresh_spell_and_button_update(self):
        def respond(op, data):
            if op == 0x06F0:
                self.assertEqual(data, bytes.fromhex("590a0000 80 00 14"))
                self.bar = self.bar._replace(buttons=self.buttons[:-1] + ((2649, 129),),
                                             spells=((2649, 129),))
            else:
                self.play.control_bar = self.bar._replace()

        self.world.send_packet.side_effect = respond
        result = self.command("pet-autocast 2649 off")
        self.assertEqual((result["status"], result["previous"], result["autocast"]), ("changed", True, False))
        self.assertEqual([call.args[0] for call in self.world.send_packet.call_args_list], [0x135B, 0x06F0, 0x135B])
        self.assertEqual(self.command("pet-autocast 2649 off")["status"], "unchanged")

    def test_autocast_ignores_unknown_and_fixed_spells(self):
        for line in ("pet-autocast", "pet-autocast 1", "pet-autocast 0 on", "pet-autocast 4 2"):
            with self.assertRaises(ValueError):
                self.command(line)
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.command("pet-autocast 9 on")["status"], "unknown_spell")
        self.assertEqual(self.command("pet-autocast 61684 on")["status"], "not_toggleable")
        self.assertEqual(self.command("pet-autocast 2649 on")["status"], "unchanged")
        self.assertEqual([call.args[0] for call in self.world.send_packet.call_args_list], [0x135B] * 3)

    def test_autocast_rejects_missing_or_partial_confirmation(self):
        result = self.command("pet-autocast 35290 on")
        self.assertEqual((result["status"], result["autocast"]), ("unconfirmed", False))
        self.assertEqual(self.world.send_packet.call_args_list[1].args[1][4:], bytes.fromhex("80 80 14"))
        self.bar = self.bar._replace(spells=((35290, 193),))
        self.assertEqual(self.command("pet-autocast 35290 on")["status"], "unconfirmed")
