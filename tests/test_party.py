import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call, patch

from wowcli.cli import BitWriter, ByteReader, WorldClient, run_verb
from wowcli.gameplay import party, party_packets as packets


class ReadyCheckTests(unittest.TestCase):
    def setUp(self):
        self.party = party.Party()
        self.party.rosters[0] = {"guid": "40", "leader_guid": "1", "members": [
            {"guid": "1", "name": "Frostleaf", "assistant": False},
            {"guid": "2", "name": "Stoneleaf", "assistant": False},
        ]}
        self.world = SimpleNamespace(party=self.party, char_guid=2, emit=Mock(), events=[],
                                     play=SimpleNamespace(_wait=lambda check, _: check()), ready_check=Mock())

    def action(self, line):
        run_verb(self.world, None, line, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("group_action",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_start_checks_permissions_and_wait_keeps_native_completion(self):
        blocked = self.action("ready-check")
        self.assertEqual((blocked["status"], blocked["reason"]), ("not_sent", "not_leader_or_assistant"))
        self.world.ready_check.assert_not_called()

        self.party.rosters[0]["members"][1]["assistant"] = True
        self.world.ready_check.side_effect = lambda: self.party._ready_start(self.world, "40", "2", 35000)
        with patch("wowcli.gameplay.party.time.monotonic", return_value=100.0) as now:
            self.assertEqual(self.action("ready-check")["status"], "started")
            now.return_value = 105.0
            read = self.action("ready-check status")["ready_check"]
            self.assertEqual(read["remaining_ms"], 30000)
            self.assertEqual(read["counts"], {"ready": 1, "not_ready": 0, "pending": 1, "no_response": 0})
            self.assertIsNone(read["all_ready"])
            self.assertEqual(self.action("ready-check wait timeout=1")["status"], "timed_out")

            def finish(predicate, timeout):
                self.assertFalse(predicate())
                self.assertEqual(timeout, 40.0)
                self.party._ready_end(self.world, "40")
                return predicate()

            self.world.play._wait = finish
            outcome = self.action("ready-check wait")
        self.assertEqual(outcome["status"], "completed")
        check = outcome["awaited_check"]
        self.assertEqual(check["counts"], {"ready": 1, "not_ready": 0, "pending": 0, "no_response": 1})
        self.assertFalse(check["all_ready"])
        self.assertEqual(check["remaining_ms"], 0)
        events = [entry for entry in self.world.emit.call_args_list if entry.args[0] == "group_ready_check_completed"]
        self.assertEqual(json.loads(events[0].kwargs["data"]), check)

    def test_a_replacement_check_does_not_complete_the_one_being_awaited(self):
        self.party._ready_start(self.world, "40", "1", 35000)

        def replace_check(predicate, timeout):
            self.party._ready_start(self.world, "40", "2", 35000)
            return predicate()

        self.world.play._wait = replace_check
        outcome = self.action("ready-check wait timeout=1")
        self.assertEqual(outcome["status"], "replaced")
        self.assertEqual(outcome["awaited_check"]["initiator_guid"], "1")
        self.assertEqual(outcome["ready_check"]["initiator_guid"], "2")


class GroupConversionTests(unittest.TestCase):
    def setUp(self):
        self.state = party.Party()
        self.group = {"guid": "40", "leader_guid": "10", "group_type": 0, "raid": False,
                      "lfg": False, "members": [{"guid": "10"}, {"guid": "20"}]}
        self.state.rosters[0] = self.group
        self.world = SimpleNamespace(char_guid=10, party=self.state, group_raid_convert=Mock(), emit=Mock(),
                                     play=SimpleNamespace(_wait=Mock(side_effect=lambda check, _: check())))

    def command(self, line):
        run_verb(self.world, None, line, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("group_action",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_raid_and_group_report_the_new_roster_and_avoid_duplicate_requests(self):
        def convert(to_raid):
            self.state.rosters[0] = dict(self.group, raid=to_raid, group_type=2 if to_raid else 0)

        self.world.group_raid_convert.side_effect = convert
        for command, target in (("raid", True), ("raid group", False)):
            result = self.command(command)
            self.assertEqual((result["status"], result["requested_raid"], result["group"]["raid"]),
                             ("converted", target, target))
            self.assertEqual(self.command(command)["status"], "unchanged")
        self.assertEqual(self.world.group_raid_convert.call_args_list, [call(True), call(False)])

    def test_party_success_and_unrelated_rosters_cannot_confirm_a_conversion(self):
        self.state.results[party.INVITE_OPERATION] = {"result": 0}
        self.assertEqual(self.command("raid")["status"], "unconfirmed")
        self.world.group_raid_convert.side_effect = lambda _: self.state.rosters.update({
            0: dict(self.group, guid="41", raid=True)
        })
        self.assertEqual(self.command("raid")["status"], "group_changed")

    def test_invalid_requests_leave_the_group_untouched(self):
        for command, changes, status in (
            ("raid", {"leader_guid": "20"}, "not_leader"),
            ("raid", {"members": [{"guid": "10"}]}, "too_few_members"),
            ("raid", {"lfg": True}, "lfg_group"),
            ("raid group", {"raid": True, "group_type": 3}, "battleground_group"),
            ("raid group", {"raid": True, "members": [{}] * 6}, "too_many_members"),
        ):
            with self.subTest(status=status):
                self.state.rosters[0] = dict(self.group, **changes)
                self.assertEqual(self.command(command)["status"], status)
        self.state.rosters.clear()
        self.assertEqual(self.command("raid")["status"], "not_grouped")
        for command in ("raid grup", "raid group extra"):
            with self.assertRaises(ValueError):
                self.command(command)
        self.world.group_raid_convert.assert_not_called()


class GroupRemovalTests(unittest.TestCase):
    def setUp(self):
        self.state = party.Party()
        self.world = SimpleNamespace(char_guid=10, party=self.state, group_uninvite=Mock(), emit=Mock(),
                                     play=SimpleNamespace(_wait=Mock(side_effect=lambda check, _: check())))
        self.world.resolve_target = lambda who: WorldClient.resolve_target(self.world, who)
        self.members = [{"guid": str(guid), "name": name} for guid, name in
                        ((10, "Aldric"), (20, "Bram"), (30, "Selia"))]
        self.group = {"guid": "40", "leader_guid": "10", "members": self.members, "loot_method": 3}
        self.state._set_roster(self.world, 0, self.group)

    def remove(self, target="Bram"):
        run_verb(self.world, None, "uninvite " + target, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("group_action",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_only_new_absence_in_the_same_group_confirms_removal(self):
        self.state.results[1] = {"result_code": 7}
        self.assertEqual(self.remove()["status"], "unconfirmed")
        self.world.group_uninvite.side_effect = lambda *_: self.state._set_roster(
            self.world, 0, dict(self.group, members=self.members[::2]))
        result = self.remove("Bram ready check")
        self.world.group_uninvite.assert_called_with(20, "ready check")
        self.assertEqual((result["status"], result["target_guid"]), ("removed", "20"))
        self.assertTrue(result["request_sent"])
        self.assertEqual(self.remove("999")["status"], "unconfirmed")
        self.world.group_uninvite.side_effect = lambda *_: self.state._set_roster(self.world, 0, None)
        self.assertEqual(self.remove("Selia")["status"], "group_changed")
        self.assertFalse(self.remove("Selia")["request_sent"])

    def test_refused_or_invalid_removals(self):
        for target in ("", "Aldric", "Missing"):
            with self.assertRaises(ValueError):
                self.remove(target)
        self.world.group_uninvite.assert_not_called()
        self.world.group_uninvite.side_effect = lambda *_: self.state.results.update({1: {"result_code": 7}})
        result = self.remove()
        self.assertEqual((result["status"], result["result"]["result_code"]), ("rejected", 7))


class GroupRoleTests(unittest.TestCase):
    def setUp(self):
        self.state = party.Party()
        self.members = [{"guid": "10", "name": "Leader", "roles": 1, "online": True},
                        {"guid": "20", "name": "Bot", "roles": 4, "online": True}]
        self.group = {"guid": "40", "slot": 0, "group_type": 0, "lfg": False,
                      "leader_guid": "10", "members": self.members}
        self.state.rosters[0] = self.group
        self.world = SimpleNamespace(char_guid=10, party=self.state, group_set_role=Mock(), emit=Mock(),
                                     play=SimpleNamespace(_wait=lambda check, _: check()))

    def command(self, line):
        run_verb(self.world, None, line, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("group_action",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_select_and_clear_only_my_combat_role(self):
        self.world.group_set_role.side_effect = lambda slot, mask: self.members[0].update(roles=mask)
        self.assertEqual(self.command("group-role tank")["status"], "changed")
        self.assertEqual(self.command("group-role tank")["status"], "unchanged")
        self.assertEqual(self.command("group-role healer")["status"], "changed")
        self.assertEqual(self.command("group-role none")["status"], "changed")
        self.assertEqual(self.world.group_set_role.call_args_list, [call(0, 3), call(0, 5), call(0, 1)])
        self.assertEqual(self.members[1]["roles"], 4)

    def test_leader_assigns_a_members_role_and_waits_for_their_roster_update(self):
        self.world.group_set_role.side_effect = lambda slot, mask, guid: self.members[1].update(roles=mask)
        result = self.command("group-role dps target=bot")
        self.assertEqual((result["status"], result["target_guid"]), ("changed", "20"))
        self.assertEqual(self.command("group-role dps target=20")["status"], "unchanged")
        self.world.group_set_role.assert_called_once_with(0, 8, 20)
        self.assertEqual(self.members[0]["roles"], 1)

    def test_target_role_needs_an_online_member_and_group_leadership(self):
        self.assertEqual(self.command("group-role dps target=99")["status"], "member_not_found")
        self.members[1]["online"] = False
        self.assertEqual(self.command("group-role dps target=Bot")["status"], "member_offline")
        self.members[1]["online"] = True
        self.group["leader_guid"] = "20"
        self.assertEqual(self.command("group-role dps target=Bot")["status"], "not_leader")
        self.world.group_set_role.assert_not_called()

    def test_same_group_roster_required(self):
        self.assertEqual(self.command("group-role healer")["status"], "unconfirmed")
        self.world.group_set_role.side_effect = lambda *_: self.state.rosters.update(
            {0: dict(self.group, guid="41", members=[{"guid": "10", "roles": 9}])})
        self.assertEqual(self.command("group-role dps")["status"], "group_changed")

    def test_invalid_and_managed_groups_do_not_send(self):
        for command in ("group-role leader", "group-role", "group-role tank dps"):
            with self.assertRaises(ValueError):
                self.command(command)
        for changes in ({"lfg": True}, {"group_type": 1}):
            self.state.rosters[0] = dict(self.group, **changes)
            self.assertEqual(self.command("group-role dps")["status"], "managed_group")
        self.state.rosters.clear()
        self.assertEqual(self.command("group-role dps")["status"], "not_grouped")
        self.world.group_set_role.assert_not_called()

    def test_role_poll_requires_fresh_initiator_and_records_new_self_answers(self):
        self.world.send_packet = Mock()
        poll = bytes.fromhex("04 00 0b")  # Slot 0, initiator 10.
        self.state.receive(self.world, 0x1007, ByteReader(poll))
        self.assertEqual(self.command("role-poll")["status"], "unconfirmed")
        self.world.send_packet.assert_called_once_with(0x1882, b"\x00")
        self.world.send_packet.side_effect = lambda *_: self.state.receive(self.world, 0x1007, ByteReader(poll))
        self.assertEqual(self.command("role-poll")["status"], "started")
        self.assertEqual(self.command("group-role none")["status"], "unconfirmed")
        self.world.group_set_role.side_effect = lambda *_: self.state._role_change(
            self.world, {"member_guid": "10", "assigner_guid": "10", "roles": 1})
        answer = self.command("group-role none")
        self.assertEqual(answer["status"], "answered")
        self.assertEqual(answer["role_poll"]["responses"], {"10": 1})
        self.assertEqual(self.command("group-role none")["status"], "unchanged")
        self.assertEqual(self.world.group_set_role.call_count, 2)
        self.state._role_change(self.world, {"member_guid": "20", "assigner_guid": "10", "roles": 4})
        self.assertNotIn("20", self.state.role_poll["responses"])
        self.state._role_change(self.world, {"member_guid": "20", "assigner_guid": "20", "roles": 4})
        self.assertEqual(self.state.role_poll["responses"]["20"], 4)
        self.assertEqual(self.command("role-poll")["role_poll"]["responses"], {})
        self.state._set_roster(self.world, 0, None)
        self.assertFalse(self.state.polls)
        self.assertEqual(self.command("role-poll")["status"], "not_grouped")

    def test_role_poll_ignores_unknown_members_and_bad_packets(self):
        self.world.send_packet = Mock()
        self.state._poll_start(self.world, 0, "99")
        self.state._poll_start(self.world, 1, "10")
        self.assertIsNone(self.state.role_poll)
        with self.assertRaises(ValueError):
            packets.decode_role_poll(ByteReader(bytes.fromhex("04 03 0b")))
        self.group["lfg"] = True
        self.assertEqual(self.command("role-poll")["status"], "managed_group")
        self.world.send_packet.assert_not_called()

    def test_role_request_and_broadcast_use_distinct_guids_and_old_mask(self):
        self.world.char_guid = (7 << 56) + 10
        self.world.send_packet = Mock()
        WorldClient.group_set_role(self.world, 0, 8)
        self.world.send_packet.assert_called_once_with(0x1A92, bytes.fromhex("00 08000000 60 06 0b"))
        packet = bytes.fromhex("4700 04000000 060615 00 0b 08000000")
        self.state.receive(self.world, 0x1E1F, ByteReader(packet))
        self.assertEqual(self.world.emit.call_args.args, ("group_role_changed",))
        event = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual(event, {"assigner_guid": str(self.world.char_guid), "member_guid": str((7 << 56) + 20),
                                 "previous_roles": 4, "roles": 8, "role_names": ["dps"]})
        with self.assertRaises(ValueError):
            packets.decode_role_change(ByteReader(packet + b"X"))


class PartyTests(unittest.TestCase):
    def test_invitation_names_the_inviter_and_guid_identifies_the_recipient(self):
        bits = BitWriter()
        bits.bits(0, 18)
        bits.bits(6, 6)
        bits.bits(0b001, 3)
        bits.bits(0, 26)
        bits.bits(0b0100, 4)
        payload = bits.flush() + b"\x11" + bytes(20) + b"Aldric" + bytes(4)
        result = packets.decode_invitation(ByteReader(payload))
        self.assertEqual(result, {"inviter": "Aldric", "invited_guid": "16",
                                  "can_accept": True, "cross_realm": False})

    def test_group_notifications_are_independent_of_roster_updates(self):
        world = SimpleNamespace(char_guid=20, emit=Mock())
        state = party.Party()
        home = {"guid": "31", "leader_guid": "20", "loot_method": 3,
                "members": [{"guid": "20", "name": "Aldric"}]}
        state._set_roster(world, 0, home)
        self.assertIsNone(state.snapshot()["last_notice"])
        name = "\u83f2\u96ea".encode("utf-8")
        for opcode, payload, expected in (
            (0x18BF, b"\x00\x18" + name, {"kind": "leader_changed", "leader_name": name.decode()}),
            (0x1313, b"", {"kind": "removed"}),
            (0x1B27, b"", {"kind": "disbanded"}),
        ):
            self.assertIn(opcode, party.REPLIES)
            state.receive(world, opcode, ByteReader(payload))
            self.assertEqual(state.snapshot()["last_notice"], expected)
            self.assertEqual(world.emit.call_args.args, ("group_notice",))
            self.assertEqual(json.loads(world.emit.call_args.kwargs["data"]), expected)
            self.assertEqual(state.group, dict(home, slot=0))
        state._set_roster(world, 0, None)
        self.assertEqual(state.snapshot()["last_notice"], {"kind": "disbanded"})
        self.assertIsNone(state.group)

    def test_invalid_group_notice_preserves_the_last_valid_one(self):
        state = party.Party()
        world = SimpleNamespace(emit=Mock())
        state.receive(world, packets.UNINVITE, ByteReader(b""))
        for opcode, payload in ((packets.SET_LEADER, b"\x00\x00"), (packets.SET_LEADER, b"\x00\x18A"),
                                (packets.UNINVITE, b"X"), (packets.DESTROYED, b"X")):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                state.receive(world, opcode, ByteReader(payload))
        self.assertEqual(state.last_notice, {"kind": "removed"})
        world.emit.assert_called_once()

    def test_roster_removal_decodes_without_optional_difficulty_and_loot(self):
        payload = bytes(5) + struct.pack("<BBiIB", 0x10, 1, -1, 42, 0)
        self.assertEqual(packets.decode_roster(ByteReader(payload)), (1, None))

    def test_leaving_instance_group_preserves_home_group(self):
        world = SimpleNamespace(char_guid=20, emit=Mock())
        state = party.Party()
        home = {"guid": "31", "leader_guid": "20", "loot_method": 3,
                "members": [{"guid": "20", "name": "Aldric"}]}
        instance = {"guid": "32", "leader_guid": "21", "loot_method": 4,
                    "members": [{"guid": "20", "name": "Aldric"}, {"guid": "21", "name": "Bram"}]}
        state._set_roster(world, 0, home)
        state._set_roster(world, 1, instance)
        self.assertEqual(world.group_guid, 32)
        state._set_roster(world, 1, None)
        self.assertEqual(world.group_guid, 31)
        self.assertEqual(world.group_members, {"aldric": 20})

    def test_ready_start_decodes_initiator_and_duration(self):
        payload = b"\x02\x10" + struct.pack("<I", 35000) + b"\x64\x11\x00"
        self.assertEqual(packets.decode_ready_start(ByteReader(payload)), ("101", "16", 35000))

    def test_only_named_pending_invitation_can_be_accepted(self):
        state = party.Party()
        state.invitation = {"inviter": "Aldric", "invited_guid": "16", "can_accept": True}
        world = SimpleNamespace(char_guid=16, party=state, group_accept=Mock())
        with self.assertRaisesRegex(ValueError, "different character"):
            party.execute(world, "accept", ["Bram"])
        world.group_accept.assert_not_called()
        self.assertEqual(state.invitation["inviter"], "Aldric")
