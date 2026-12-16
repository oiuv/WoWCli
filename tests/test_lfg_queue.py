import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import lfg_queue, lfg_queue_packets as packets


def queue_update(code=13, queue_id=22, *, queued=True):
    bits = BitWriter()
    bits.bits(1, 8)  # One-byte comment.
    bits.bit(1)
    bits.bit(queued)
    bits.bits(1, 22)
    bits.bits(0b001, 3)  # Owner GUID 0x1234.
    bits.bit(queued)
    bits.bits(0b001, 3)
    bits.bit(1)
    bits.bit(queued)
    bits.bits(0, 26)
    return (bits.flush() + struct.pack("<4B2I", 0, 0, 0, code, 8, queue_id)
            + b"x" + struct.pack("<I", 0x06000102) + b"\x35\x13" + struct.pack("<IBI", 1700000000, 1, 3))


def wait_status(queue_id=22):
    return (b"\x14" + struct.pack("<I", 3) + b"\x35"
            + struct.pack("<Ii", 27, -1) + struct.pack("<iBiBiB", -1, 1, 15, 1, 40, 2)
            + struct.pack("<II", 1700000000, queue_id) + b"\x13" + struct.pack("<iI", -1, 0x06000102))


def denied_join():
    bits = BitWriter()
    bits.bits(0b0001, 4)
    bits.bits(1, 22)
    bits.bit(0)
    bits.bits(1, 20)
    bits.bits(0b0100010, 7)
    bits.bits(0b0100, 4)
    return (bits.flush() + b"\x20" + struct.pack("<4I", 1, 2, 0, 0)
            + b"\x13\x35\x00" + struct.pack("<3I", 123, 0, 3) + b"\x13\x35")


def role_chosen(guid=67, roles=4):
    # Only byte zero is present. Bit 5 indicates whether roles were selected.
    return bytes((0x0c if roles else 0x08, 0, guid ^ 1)) + struct.pack("<I", roles)


def role_check(state=2, member_roles=0):
    bits = BitWriter()
    bits.bits(2, 21)
    for ready in (True, bool(member_roles)):
        bits.bit(ready)
        bits.bits(0x40, 8)  # Only byte zero is present in each member GUID.
    bits.bits(0, 2)
    bits.bits(1, 22)
    bits.bits(0, 6)
    bits.bit(state == 2)
    return (bytes((0, state)) + bits.flush()
            + struct.pack("<BIBBIBI", 20, 2, 0x33, 23, member_roles, 0x42, 0x06000102))


class LfgQueueTests(unittest.TestCase):
    def setUp(self):
        self.queue = lfg_queue.LfgQueue()
        self.world = SimpleNamespace(
            lfg_queue=self.queue, emit=Mock(), events=[], lfg_join=Mock(), lfg_set_roles=Mock(), char_guid=67,
            party=SimpleNamespace(group={"members": [{"guid": "50", "name": "Starwillow"},
                                                     {"guid": "67", "name": "Moonbranch"}]}),
        )

    def _receive(self, opcode, body):
        self.queue.receive(self.world, opcode, ByteReader(body))

    def _command(self, command, event):
        run_verb(self.world, None, command, strict=True)
        call = self.world.emit.call_args
        self.assertEqual(call.args[0], event)
        return json.loads(call.kwargs["data"])

    def test_continue_offer_stays_with_the_leader_of_the_matching_group(self):
        self.assertIn(0x1EAB, lfg_queue.REPLIES)
        self.world.client_catalog = SimpleNamespace(lookup=lambda kind, key: None)
        self.world.map_id = 960
        self.world.party.removal_votes = {}
        group = self.world.party.group
        group.update(guid="42", leader_guid="50", lfg=True, lfg_dungeon_id=464)
        entry = 0x010001D0
        self._receive(0x1EAB, struct.pack("<I", entry))
        call = self.world.emit.call_args
        self.assertEqual(call.args, ("lfg_continue_offer",))
        expected = {"dungeon_id": 464, "dungeon_entry": entry, "group_guid": "42"}
        self.assertEqual(json.loads(call.kwargs["data"]), expected)
        self.assertIsNone(self._command("lfg-status", "lfg_status")["last_continue_offer"])
        group["leader_guid"] = "67"
        current = self._command("lfg-status", "lfg_status")
        self.assertEqual(current["last_continue_offer"], expected)
        self.assertEqual(current["queues"], [])
        self.world.lfg_join.assert_not_called()
        self.assertIsNone(self._command("lfg-status 22", "lfg_status")["last_continue_offer"])
        for diff in ({"guid": "43"}, {"lfg_dungeon_id": 465}, {"lfg": False}, {"leader_guid": "50"}):
            self.world.party.group = dict(group, **diff)
            self.assertIsNone(self._command("lfg-status", "lfg_status")["last_continue_offer"])
        self.world.party.group = None
        self.assertIsNone(self._command("lfg-status", "lfg_status")["last_continue_offer"])

    def test_invalid_continue_offers_never_attach_to_the_next_group(self):
        self._receive(packets.OFFER_CONTINUE, struct.pack("<I", 464))
        self.assertIsNone(self.queue.last_continue_offer["group_guid"])
        for raw in (b"", bytes(4), b"\x01" + bytes(4)):
            with self.assertRaises((struct.error, ValueError, IndexError)):
                self._receive(packets.OFFER_CONTINUE, raw)
        self.assertEqual(self.world.emit.call_count, 1)

    def test_queue_updates_and_wait_are_scoped_by_queue_id(self):
        self._receive(packets.UPDATE, queue_update())
        self._receive(packets.UPDATE, queue_update(queue_id=23))
        self._receive(packets.WAIT, wait_status())
        snapshot = self._command("lfg-status 22", "lfg_status")
        queue, = snapshot["queues"]
        self.assertEqual((queue["status"], queue["owner_guid"], queue["dungeon_ids"], queue["roles"]),
                         ("queued", str(0x1234), [258], ["dps"]))
        self.assertIsNone(queue["wait"]["estimate_seconds"])
        self.assertEqual(queue["wait"]["queued_seconds"], 27)
        self.assertEqual(queue["wait"]["roles_needed"], {"tank": 1, "healer": 1, "dps": 2})
        self.assertEqual(queue["wait"]["estimates_by_role"], {"tank": None, "healer": 15, "dps": 40})
        self._receive(packets.UPDATE, queue_update(8, queued=False))
        snapshot = self._command("lfg-status", "lfg_status")
        self.assertEqual([entry["queue_id"] for entry in snapshot["queues"]], [23])
        self.assertIsNone(snapshot["queues"][0]["wait"])
        self.assertEqual(snapshot["last_update"]["status"], "removed")
        self.assertEqual(self.world.events, [("lfg_queued", 22), ("lfg_queued", 23)])

    def test_refresh_requires_new_type_15_updates_for_the_requested_queue(self):
        self._receive(packets.UPDATE, queue_update(15))
        self._receive(packets.WAIT, wait_status())
        self.world.play = SimpleNamespace(_wait=lambda check, _: check())
        self.world.send_packet = Mock()
        cached = self._command("lfg-status 22", "lfg_status")
        self.assertNotIn("refresh", cached)
        self.world.send_packet.assert_not_called()

        def unrelated(*_):
            self._receive(packets.UPDATE, queue_update(15, queue_id=23))
            self._receive(packets.UPDATE, queue_update(13, queue_id=22))

        self.world.send_packet.side_effect = unrelated
        result = self._command("lfg-status 22 refresh=1", "lfg_status")
        self.world.send_packet.assert_called_once_with(0x032D)
        self.assertEqual(result["refresh"], {"status": "unconfirmed", "updates": [], "unconfirmed_queue_ids": [22]})
        self.assertEqual(result["queues"], [dict(cached["queues"][0], update_code=13)])
        self.assertIsNone(self.queue.refresh_replies)

        self.world.send_packet.side_effect = lambda *_: self._receive(packets.UPDATE, queue_update(15))
        result = self._command("lfg-status refresh=1", "lfg_status")
        self.assertEqual(result["refresh"]["status"], "partial")
        self.assertEqual(result["refresh"]["unconfirmed_queue_ids"], [23])
        result = self._command("lfg-status 22 refresh=1", "lfg_status")
        self.assertEqual(result["refresh"]["status"], "received")
        self.assertEqual(result["refresh"]["updates"][0]["queue_id"], 22)
        self.assertEqual(result["queues"][0]["wait"], cached["queues"][0]["wait"])

    def test_nonqueued_update_stops_showing_a_stale_queued_row(self):
        self._receive(packets.UPDATE, queue_update())
        self.world.play = SimpleNamespace(_wait=lambda check, _: check())
        self.world.send_packet = Mock(side_effect=lambda *_: self._receive(
            packets.UPDATE, queue_update(15, queued=False)))
        for command in ("lfg-status refresh=0", "lfg-status refresh=1 refresh=1", "lfg-status 3 2"):
            with self.assertRaises(ValueError):
                self._command(command, "lfg_status")
        self.world.send_packet.assert_not_called()
        result = self._command("lfg-status refresh=1", "lfg_status")
        self.assertEqual(result["queues"], [])
        self.assertEqual(result["refresh"]["status"], "received")
        self.assertFalse(result["refresh"]["updates"][0]["queued"])

    def test_join_uses_fresh_result_and_explains_denial(self):
        self.world.play = SimpleNamespace(_wait=lambda condition, timeout: condition())
        request = self._command("lfg-join 1 roles=damage", "lfg_join")
        self.world.lfg_join.assert_called_once_with(1, roles=8)
        self.assertEqual(request["status"], "unconfirmed")

        def wait(condition, timeout):
            self.assertFalse(condition())
            self._receive(packets.JOIN_RESULT, denied_join())
            return condition()

        self.world.play._wait = wait
        request = self._command("lfg-join 1 roles=dps", "lfg_join")
        self.assertEqual(request["status"], "rejected")
        self.assertEqual(request["result"]["reason"], "requirements_not_met")
        member, = request["result"]["members"]
        self.assertEqual(member["guid"], str(0x1234))
        self.assertEqual(member["locks"], [{"dungeon_id": 1, "code": 2, "reason": "level_too_low"}])

    def test_join_previews_without_queuing_and_checks_regular_party_leader(self):
        self.world.lfg_eligibility = SimpleNamespace(preview_join=Mock(return_value={"status": "blocked"}))
        preview = self._command("lfg-join 1 roles=tank preview=1", "lfg_join_preview")
        self.assertEqual(preview, {"status": "blocked", "roles": ["tank"]})
        self.world.lfg_eligibility.preview_join.assert_called_once_with(self.world, 1)

        self.world.party.group.update(leader_guid="50", lfg=False)
        join = self._command("lfg-join 1 roles=dps", "lfg_join")
        self.assertEqual((join["status"], join["reason"], join["leader_guid"]), ("not_sent", "not_leader", "50"))
        self.world.lfg_join.assert_not_called()

        self.world.party.group["lfg"] = True
        self.world.play = SimpleNamespace(_wait=lambda condition, _: condition())
        self.assertEqual(self._command("lfg-join 1 roles=dps", "lfg_join")["status"], "unconfirmed")
        self.world.lfg_join.assert_called_once_with(1, roles=8)

    def test_leave_packet_uses_client_queue_id_and_packed_player(self):
        packet = packets.encode_leave(0x0807060504030201, 22)
        self.assertEqual(packet, struct.pack("<4I", 8, 0, 3, 22) + bytes.fromhex("ff 04 07 02 06 03 05 09 00"))

    def test_leave_matches_its_removal_even_with_other_updates_in_one_pump(self):
        self._receive(packets.UPDATE, queue_update())
        self._receive(packets.UPDATE, queue_update(queue_id=23))
        self.world.lfg_leave = Mock()

        def remove(condition, timeout):
            self._receive(packets.UPDATE, queue_update(8, 23, queued=False))
            self.assertFalse(condition())
            self._receive(packets.UPDATE, queue_update(8, 22, queued=False))
            self._receive(packets.UPDATE, queue_update(queue_id=24))
            self.assertTrue(condition())

        self.world.play = SimpleNamespace(_wait=remove)
        row = self._command("lfg-leave 22", "lfg_leave_result")
        self.world.lfg_leave.assert_called_once_with(22)
        self.assertEqual((row["status"], row["removal"]["queue_id"]), ("removed", 22))
        self.assertEqual(list(self.queue.queues), [24])

    def test_leave_silence_or_old_removal_does_not_end_a_queue(self):
        self._receive(packets.UPDATE, queue_update(8, queued=False))
        self._receive(packets.UPDATE, queue_update())
        self.world.lfg_leave = Mock()
        self.world.play = SimpleNamespace(_wait=lambda condition, timeout: condition())
        row = self._command("lfg-leave", "lfg_leave_result")
        self.world.lfg_leave.assert_called_once_with(22)
        self.assertEqual((row["status"], row["removal"]), ("unconfirmed", None))
        self.assertIn(22, self.queue.queues)
        self.assertIsNone(self.queue.pending_leave)

    def test_leave_requires_a_known_queue_and_group_leader(self):
        self.world.lfg_leave = Mock()
        self.assertEqual(self._command("lfg-leave", "lfg_leave_result")["reason"], "queue_not_observed")
        self._receive(packets.UPDATE, queue_update())
        self.world.party.group["leader_guid"] = "50"
        row = self._command("lfg-leave 22", "lfg_leave_result")
        self.assertEqual((row["status"], row["reason"], row["request_sent"]), ("not_sent", "not_leader", False))
        for bad in ("-1", "0", "1 2", "4294967296", "a"):
            with self.assertRaises(ValueError):
                self._command("lfg-leave " + bad, "lfg_leave_result")
        self.world.lfg_leave.assert_not_called()

    def test_individual_selection_and_overall_check_are_distinct(self):
        self._receive(packets.ROLE_CHECK, role_check())

        def confirm(condition, timeout):
            self._receive(0x1A1F, role_chosen())
            self.assertFalse(condition())
            self._receive(packets.ROLE_CHECK, role_check(4, 4))
            self.assertTrue(condition())

        self.world.play = SimpleNamespace(_wait=confirm)
        result = self._command("lfg-roles heal", "lfg_roles_result")
        self.world.lfg_set_roles.assert_called_once_with(4)
        self.assertEqual((result["status"], result["role_check_status"]), ("confirmed", "wrong_roles"))
        self.assertEqual(result["choice"], {"guid": "67", "name": "Moonbranch", "mine": True,
                                           "roles": ["healer"], "role_mask": 4, "ready": True})

    def test_declining_and_skip_without_active_check(self):
        result = self._command("lfg-roles none", "lfg_roles_result")
        self.assertEqual((result["status"], result["reason"]), ("not_sent", "no_role_check"))
        self.world.lfg_set_roles.assert_not_called()
        self._receive(packets.ROLE_CHECK, role_check())

        def decline(condition, timeout):
            self._receive(packets.ROLE_CHOSEN, role_chosen(67, 0))
            self._receive(packets.ROLE_CHECK, role_check(6))
            self.assertTrue(condition())

        self.world.play = SimpleNamespace(_wait=decline)
        result = self._command("lfg-roles none", "lfg_roles_result")
        self.world.lfg_set_roles.assert_called_once_with(0)
        self.assertEqual((result["status"], result["role_check_status"]), ("declined", "no_role"))
        self.assertFalse(result["choice"]["ready"])

    def test_old_choices_and_other_members_cannot_confirm_our_request(self):
        self._receive(packets.ROLE_CHOSEN, role_chosen())
        self._receive(packets.ROLE_CHECK, role_check())

        def other_member(condition, timeout):
            self._receive(packets.ROLE_CHOSEN, role_chosen(50, 4))
            choice = json.loads(self.world.emit.call_args.kwargs["data"])
            self.assertEqual((choice["mine"], choice["name"]), (False, "Starwillow"))
            self._receive(packets.ROLE_CHECK, role_check())
            self.assertFalse(condition())

        self.world.play = SimpleNamespace(_wait=other_member)
        result = self._command("lfg-roles healer", "lfg_roles_result")
        self.assertEqual(result["status"], "unconfirmed")
        self.assertIsNone(result["choice"])

    def test_role_choice_masks_and_invalid_payloads(self):
        packet = bytes.fromhex("ff 80 00 05 06") + struct.pack("<I", 10) + bytes.fromhex("07 03 04 02 09")
        self._receive(packets.ROLE_CHOSEN, packet)
        self.assertEqual(self.world.emit.call_args.args, ("lfg_role_chosen",))
        notice = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((notice["guid"], notice["roles"]), (str(0x0807060504030201), ["tank", "dps"]))
        for bad in (packet[:-1], packet + b"x", role_chosen()[:3] + bytes(4)):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                self._receive(packets.ROLE_CHOSEN, bad)

    def test_roles_and_finished_join_result(self):
        self._receive(packets.ROLE_CHECK, role_check())
        check = self._command("lfg-status", "lfg_status")["role_check"]
        self.assertEqual((check["status"], check["dungeon_ids"], check["leader_guid"]), ("choosing", [258], "50"))
        self.assertEqual([(m["name"], m["ready"], m["roles"]) for m in check["members"]],
                         [("Starwillow", True, ["tank"]), ("Moonbranch", False, [])])
        self._receive(packets.ROLE_CHECK, role_check(1, 4))
        check = self._command("lfg-status", "lfg_status")["role_check"]
        self.assertEqual(check["status"], "finished")
        self.assertEqual(check["members"][1]["roles"], ["healer"])

        reply = bytes(4) + struct.pack("<2B3I", 28, 1, 123, 22, 3)
        result = packets.decode_join_result(ByteReader(reply))
        self.assertEqual((result["status"], result["code"], result["reason"]),
                         ("accepted", 28, "role_check_finished"))
