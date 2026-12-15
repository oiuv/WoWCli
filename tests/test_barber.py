import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli, command_help
from wowcli.gameplay import barber


LOOK, FACIAL = cli.UF_UNIT_END + 0x006, cli.UF_PLAYER_BYTES_2


class BarberTests(unittest.TestCase):
    def setUp(self):
        self.money = 5000
        self.posture = 0
        self.player = cli.TrackedObject(23, 4)
        self.player.fields.update({
            LOOK: 3 | (1 << 16) | (2 << 24), FACIAL: 0,
            cli.UF_UNIT_BYTES_0: 1 | (3 << 16) | (1 << 24), cli.UF_UNIT_LEVEL: 90,
        })
        self.choices = {
            "hair": [{"id": 64, "value": 1}, {"id": 65, "value": 2}, {"id": 66, "value": 3}],
            "facial": [{"id": 95, "value": 0}, {"id": 96, "value": 1}],
            "skin": [{"id": 101, "value": 4}],
        }
        self.shop = barber.BarberShop()
        self.world = SimpleNamespace(
            barber=self.shop, pos=(0, 0, 0), send_packet=Mock(), emit=Mock(), gameobject_use=Mock(),
            resolve_target=int, client_catalog=SimpleNamespace(
                barber_options=Mock(return_value=(self.choices, {1: (1, 2), 2: (2, 3)})),
                barber_cost=Mock(return_value=1001.0),
            ),
            play=SimpleNamespace(
                me=lambda: self.player, money_copper=lambda: self.money, _wait=Mock(side_effect=lambda check, _: check()),
                posture=SimpleNamespace(current=lambda _: self.posture),
                objs={10: SimpleNamespace(guid=10, kind="go", go_type=32, position=lambda: (0, 3, 0))},
            ),
        )

    def dispatch(self, line, event):
        cli.run_verb(self.world, None, line, strict=True)
        call = self.world.emit.call_args
        self.assertEqual(call.args, (event,))
        return json.loads(call.kwargs["data"])

    def test_catalog_uses_realm_gender_byte_and_preview_does_not_send(self):
        view = self.dispatch("barber-options", "barber_options")
        self.world.client_catalog.barber_options.assert_called_once_with(1, 1)
        self.assertEqual((view["current"]["hair"], view["current"]["color"]), (1, 2))
        quote = self.dispatch("barber-style color=1 facial=96 skin=101", "barber_style")
        self.assertEqual((quote["status"], quote["price_copper"]), ("quote", 2002))
        self.world.send_packet.assert_not_called()

    def test_sit_confirms_realm_open_and_posture(self):
        def sit(_):
            self.shop.receive(barber.OPEN, b"")
            self.posture = 5

        self.world.gameobject_use.side_effect = sit
        result = self.dispatch("barber-sit", "barber_sit")
        self.world.gameobject_use.assert_called_once_with(10)
        self.assertEqual(result, {"chair_guid": "10", "status": "ready"})

    def test_apply_waits_for_post_style_fields_and_fee(self):
        self.posture = 5

        def wait(check, timeout):
            self.assertEqual(timeout, 2)
            self.assertFalse(check())
            self.shop.receive(barber.RESULT, b"\0\0\0\0")
            self.player.fields[LOOK] = 3 | (2 << 16) | (3 << 24)
            self.assertFalse(check())
            self.money -= 1001
            return check()

        self.world.play._wait.side_effect = wait
        result = self.dispatch("barber-style hair=65 color=3 confirm=1 wait=2", "barber_style")
        self.world.send_packet.assert_called_once_with(0x07F0, struct.pack("<4I", 0, 3, 65, 95))
        self.assertEqual((result["status"], result["observed_fee_copper"]), ("confirmed", 1001))

    def test_wrong_color_or_unseated_purchase_cannot_send(self):
        for line in ("barber-style hair=65 color=1", "barber-style hair=65 confirm=1", "barber-sit 23"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.dispatch(line, "barber_style")
        self.world.send_packet.assert_not_called()
        self.world.gameobject_use.assert_not_called()
        self.assertEqual(command_help.lookup(["barber-style"])["guides"], ["docs/items/equipment.md"])
