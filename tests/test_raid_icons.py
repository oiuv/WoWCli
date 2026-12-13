import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, WorldClient, run_verb
from wowcli.gameplay import party, party_packets as packets


def listing(slot=0):
    bits = BitWriter()
    bits.bits(1, 23)
    bits.bits(0x02, 8)  # target byte 0 only
    return bits.flush() + bytes((20 ^ 1, 7, slot))


# actor GUID 10 and target GUID 20 both have only their low bytes set.
MARK = bytes((0x20, 0x02, 0, 10 ^ 1, 20 ^ 1, 7))
CLEAR = bytes((0x20, 0, 0, 10 ^ 1, 7))


class RaidIconTests(unittest.TestCase):
    def setUp(self):
        self.party = party.Party()
        self.world = SimpleNamespace(char_guid=10, party=self.party, emit=Mock(), send_packet=Mock(),
                                     play=SimpleNamespace(_wait=lambda check, _: check()),
                                     resolve_target=lambda value: {"Ally": 20, "Me": 10}.get(value))
        self.world.group_raid_icon = lambda *a: WorldClient.group_raid_icon(self.world, *a)
        self.group = {"guid": "40", "leader_guid": "10", "slot": 0, "loot_method": 0,
                      "members": [{"name": "Me", "guid": "10", "flags": 0},
                                  {"name": "Ally", "guid": "20", "flags": 0}]}
        self.party.rosters[0] = self.group

    def receive(self, opcode, raw):
        self.party.receive(self.world, opcode, ByteReader(raw))

    def command(self, text):
        run_verb(self.world, None, text, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_icon_change_and_explicit_empty_guid_for_clear(self):
        self.world.send_packet.side_effect = lambda *_: self.receive(0x160B, MARK)
        marked = self.command("icon skull Ally")
        self.world.send_packet.assert_called_once_with(0x0886, bytes((0, 7, 8, 21)))
        self.assertEqual(marked["status"], "marked")
        self.assertEqual(marked["target_icons"]["icons"][0]["member"], "Ally")
        self.assertFalse(marked["target_icons"]["complete"])
        self.world.send_packet.side_effect = None
        self.assertEqual(self.command("icon 7 Ally")["status"], "unconfirmed")
        self.world.send_packet.side_effect = lambda *_: self.receive(0x160B, CLEAR)
        result = self.command("icon clear 7")
        self.world.send_packet.assert_called_with(0x0886, bytes((0, 7, 0)))
        self.assertEqual(result["status"], "cleared")
        self.assertEqual(result["target_icons"]["icons"], [])

    def test_refresh_and_list_require_new_replies_for_the_same_party(self):
        self.world.send_packet.side_effect = lambda *_: self.receive(0x0283, listing())
        result = self.command("icon list")
        self.world.send_packet.assert_called_once_with(0x0886, bytes((0, 255)))
        self.assertEqual(result["status"], "refreshed")
        self.assertTrue(result["target_icons"]["complete"])
        self.assertEqual(self.command("group-state refresh")["refresh"], "partial")
        self.world.send_packet.side_effect = None
        self.assertEqual(self.command("group-state refresh")["refresh"], "unconfirmed")
        self.party.rosters[1] = dict(self.group, slot=1, guid="41")

        def reply(*_):
            self.party._set_roster(self.world, 1, self.party.group)
            self.receive(0x0283, bytes((0, 0, 0, 1)))

        self.world.send_packet.side_effect = reply
        updated = self.command("group-state refresh")
        self.world.send_packet.assert_called_with(0x178A, bytes((1,)))
        self.assertEqual(updated["refresh"], "refreshed")
        self.assertEqual(updated["target_icons"], {"complete": True, "icons": []})
        self.party._set_roster(self.world, 1, None)
        self.assertEqual(self.command("group-state")["target_icons"]["icons"][0]["icon"], "skull")
        self.party._set_roster(self.world, 0, None)
        self.assertEqual(self.party.icons, {})
        self.assertEqual(self.command("icon list")["status"], "not_grouped")

    def test_other_player_update_cannot_confirm_own_mark(self):
        self.world.send_packet.side_effect = lambda *_: self.receive(0x160B, MARK)
        self.world.char_guid = 20
        self.assertEqual(self.command("icon skull Ally")["status"], "not_leader_or_assistant")
        self.world.send_packet.assert_not_called()
        self.group["members"][1]["flags"] = 1
        self.assertEqual(self.command("icon skull Ally")["status"], "unconfirmed")
        self.world.send_packet.assert_called_once()

    def test_invalid_targets_and_packets(self):
        for command in ("icon", "icon clear", "icon 8 Ally", "icon star", "icon skull Missing", "icon clear x"):
            with self.assertRaises(ValueError):
                self.command(command)
        self.world.send_packet.assert_not_called()
        for data in (listing(2), listing() + b"!", bytes((0, 0, 18))):
            with self.assertRaises(ValueError):
                packets.decode_icons(ByteReader(data))
        with self.assertRaises(ValueError):
            packets.decode_icon_change(ByteReader(MARK[:-1] + bytes([8])))
