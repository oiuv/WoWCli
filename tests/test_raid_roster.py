import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import run_verb
from wowcli.gameplay import party


class RaidRosterTests(unittest.TestCase):
    def setUp(self):
        self.party = party.Party()
        self.members = [{"name": "Leader", "guid": "10", "assistant": False},
                        {"name": "Ally", "guid": "20", "assistant": False}]
        for member in self.members:
            member["subgroup_number"] = 1
        self.group = {"guid": "40", "leader_guid": "10", "group_type": 2, "raid": True, "lfg": False,
                      "slot": 0, "members": self.members}
        self.party.rosters[0] = self.group
        self.world = SimpleNamespace(char_guid=10, party=self.party, emit=Mock(), send_packet=Mock(),
                                     play=SimpleNamespace(_wait=lambda check, _: check()),
                                     resolve_target=lambda name: {"Ally": 20, "Leader": 10, "20": 20}.get(name))

    def command(self, text):
        run_verb(self.world, None, text, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("group_action",))
        return json.loads(self.world.emit.call_args.kwargs["data"])["status"]

    def test_assistant_role_requires_roster_echo_and_can_be_removed(self):
        self.assertEqual(self.command("raid-assistant Ally on"), "unconfirmed")
        self.world.send_packet.assert_called_once_with(0x1897, bytes((0, 0x44, 0, 21)))

        def reply(op, body):
            self.members[1]["assistant"] = bool(body[1] & 4)

        self.world.send_packet.side_effect = reply
        self.assertEqual(self.command("raid-assistant Ally on"), "changed")
        self.assertEqual(self.command("raid-assistant 20 on"), "unchanged")
        self.assertEqual(self.command("raid-assistant 20 off"), "changed")
        self.world.send_packet.assert_called_with(0x1897, bytes((0, 0x40, 0, 21)))
        self.assertEqual(self.world.send_packet.call_count, 3)

    def test_move_uses_player_facing_numbers_and_confirms_one_member(self):
        self.assertEqual(self.command("raid-subgroup Ally 1"), "unchanged")
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.command("raid-subgroup Ally 8"), "unconfirmed")
        self.world.send_packet.assert_called_once_with(0x1799, bytes((7, 0, 2, 21)))

        def reply(op, body):
            self.members[1]["subgroup_number"] = body[0] + 1

        self.world.send_packet.side_effect = reply
        self.assertEqual(self.command("raid-subgroup Ally 8"), "changed")
        self.world.char_guid = 20
        self.assertEqual(self.command("raid-subgroup Ally 1"), "not_leader_or_assistant")
        self.members[1]["assistant"] = True
        self.assertEqual(self.command("raid-subgroup 20 1"), "changed")

    def test_invalid_or_full_subgroup_never_sends(self):
        for value in ("0", "9", "-1", "two", "1 2"):
            with self.assertRaises(ValueError):
                self.command("raid-subgroup Ally " + value)
        self.members.extend({"guid": str(i), "subgroup_number": 2, "online": False} for i in range(30, 35))
        self.assertEqual(self.command("raid-subgroup Ally 2"), "subgroup_full")
        self.world.send_packet.assert_not_called()

    def test_no_changes_outside_a_player_raid_or_without_authority(self):
        for line in ("raid-assistant Ally", "raid-assistant Ally yes", "raid-assistant Missing on"):
            with self.assertRaises(ValueError):
                self.command(line)
        self.assertEqual(self.command("raid-assistant Leader on"), "is_leader")
        self.world.char_guid = 20
        self.assertEqual(self.command("raid-assistant Ally on"), "not_leader")
        self.group["group_type"] = 3
        self.assertEqual(self.command("raid-assistant Ally on"), "managed_group")
        self.party.rosters.clear()
        self.assertEqual(self.command("raid-assistant Ally on"), "not_in_raid")
        self.world.send_packet.assert_not_called()

    def test_party_replacement_or_departure_cannot_confirm(self):
        self.world.send_packet.side_effect = lambda *_: self.members.pop()
        self.assertEqual(self.command("raid-assistant Ally on"), "member_left")
        self.members.append({"name": "Ally", "guid": "20", "assistant": False})
        self.world.send_packet.side_effect = lambda *_: self.party.rosters.clear()
        self.assertEqual(self.command("raid-assistant Ally on"), "group_changed")
