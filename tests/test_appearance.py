import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli, command_help


SELF, OTHER, NPC = 11, 12, 13
FLAGS = cli.UF_PLAYER_FLAGS
BYTES = cli.UF_UNIT_BYTES_2


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        self.player = cli.TrackedObject(SELF, 4)
        observer = cli.TrackedObject(OTHER, 4)
        observer.fields.update({FLAGS: 0x800, BYTES: 0x10001})
        objects = {SELF: self.player, OTHER: observer, NPC: cli.TrackedObject(NPC, 3)}
        self.world = SimpleNamespace(
            char_guid=SELF, resolve_target=int, send_packet=Mock(), emit=Mock(),
            play=SimpleNamespace(objs=objects, _wait=Mock(side_effect=lambda check, _: check())),
        )

    def dispatch(self, line, event):
        cli.run_verb(self.world, None, line, strict=True)
        call = self.world.emit.call_args
        self.assertEqual(call.args, (event,))
        return json.loads(call.kwargs["data"])

    def test_observe_self_and_other_and_decode_only_sheath_byte(self):
        own = self.dispatch("appearance", "appearance")
        self.assertEqual(own, {"guid": str(SELF), "helm": "show", "cloak": "show",
                               "weapon": "sheathed", "sheath_id": 0})
        other = self.dispatch(f"appearance {OTHER}", "appearance")
        self.assertEqual((other["guid"], other["cloak"], other["weapon"]), (str(OTHER), "hide", "melee"))
        self.world.send_packet.assert_not_called()

    def test_helm_and_cloak_send_boolean_bytes_and_confirm_from_update(self):
        self.player.fields[FLAGS] = 0x10000 | 0x800

        def update(check, timeout):
            self.assertFalse(check())
            self.assertEqual(timeout, 0.75)
            self.player.fields[FLAGS] |= 0x400
            return check()

        self.world.play._wait.side_effect = update
        result = self.dispatch("appearance helm hide wait=0.75", "appearance_result")
        self.world.send_packet.assert_called_once_with(0x126B, b"\x00")
        self.assertEqual((result["status"], result["appearance"]["helm"]), ("confirmed", "hide"))
        result = self.dispatch("appearance helm hide", "appearance_result")
        self.assertEqual((result["status"], result["sent"]), ("unchanged", False))
        self.world.send_packet.assert_called_once()

        self.world.play._wait.side_effect = lambda check, _: check()
        result = self.dispatch("appearance cloak show", "appearance_result")
        self.world.send_packet.assert_called_with(0x02F2, b"\x01")
        self.assertEqual((result["status"], result["appearance"]["cloak"]), ("unconfirmed", "hide"))

    def test_weapon_encodes_requested_mode_and_checks_own_update(self):
        def draw(check, timeout):
            self.assertFalse(check())
            self.player.fields[BYTES] = 0x003A0002
            return check()

        self.world.play._wait.side_effect = draw
        result = self.dispatch("appearance weapon ranged", "appearance_result")
        self.world.send_packet.assert_called_once_with(0x0249, b"\x02\x00\x00\x00\x80")
        self.assertEqual((result["status"], result["appearance"]["weapon"]), ("confirmed", "ranged"))

    def test_reject_invalid_requests_and_link_equipment_help(self):
        for line in (f"appearance {NPC}", "appearance helm hide wait=inf", "appearance weapon unarmed",
                     "appearance cloak hide wait=0", "appearance helm hide wait=1 wait=2"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                cli.run_verb(self.world, None, line, strict=True)
        self.world.send_packet.assert_not_called()
        self.assertEqual(command_help.lookup(["appearance"])["guides"], ["docs/items/equipment.md"])
