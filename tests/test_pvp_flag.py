import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.gameplay import pvp_flag


class PvpFlagTests(unittest.TestCase):
    def setUp(self):
        self.fields = {}
        self.events = []
        self.player = SimpleNamespace(u32=lambda field: self.fields.get(field, 0))
        self.world = SimpleNamespace(
            play=SimpleNamespace(me=lambda: self.player, _wait=lambda check, timeout: check()),
            send_packet=Mock(),
            emit=lambda event, data: self.events.append((event, json.loads(data))),
        )

    def run_command(self, *args):
        pvp_flag.execute(self.world, 5, 9, list(args))
        event, result = self.events[-1]
        self.assertEqual(event, "pvp_flag")
        return result

    def test_on_uses_the_high_bit_and_requires_the_effective_flag(self):
        self.world.send_packet.side_effect = lambda *args: self.fields.update({5: 0x200, 9: 0x100})
        self.assertEqual(self.run_command("on"), {
            "status": "confirmed", "requested": "on",
            "manual_enabled": True, "active": True, "disable_pending": False,
        })
        self.world.send_packet.assert_called_once_with(0x02C5, b"\x80")
        self.run_command("on")
        self.world.send_packet.assert_called_once()

    def test_off_observes_timer_without_claiming_pvp_is_disabled(self):
        self.fields.update({5: 0x200, 9: 0x100})
        self.world.send_packet.side_effect = lambda *args: self.fields.update({5: 0x40000})
        self.assertEqual(self.run_command("off"), {
            "status": "confirmed", "requested": "off",
            "manual_enabled": False, "active": True, "disable_pending": True,
        })
        self.world.send_packet.assert_called_once_with(0x02C5, b"\x00")

    def test_active_flag_without_the_timer_does_not_confirm_off(self):
        self.fields[9] = 0x100
        self.assertEqual(self.run_command("off")["status"], "unconfirmed")
        self.assertTrue(self.run_command()["active"])
        self.world.send_packet.assert_called_once_with(0x02C5, b"\x00")

    def test_absent_player_state_does_not_send_a_request(self):
        self.player = None
        self.assertEqual(self.run_command("on"), {
            "status": "unobserved", "manual_enabled": None, "active": None, "disable_pending": None,
        })
        self.world.send_packet.assert_not_called()
