import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader, WorldClient, run_verb
from wowcli.gameplay import lfg_queue, lfg_queue_packets as packets, party


def update(reason="away from keyboard", *, choice=None, active=True, yes=1, total=2, seconds=0):
    # GUID 0x1234 with bytes 0 and 1 present.
    reason = reason.encode()
    bits = BitWriter()
    bits.bit(not reason)
    bits.bit(0)
    bits.bit(choice is not None)
    bits.bit(yes >= 3)
    bits.bit(choice == "yes")
    bits.bit(0)
    if reason:
        bits.bits(len(reason), 8)
    bits.bit(active)
    bits.bits(0b100010, 6)
    return (bits.flush() + struct.pack("<II", 3, seconds) + reason + b"\x35"
            + struct.pack("<II", yes, total) + b"\x13")


class RemovalTests(unittest.TestCase):
    def setUp(self):
        self.party = party.Party()
        self.group = {"guid": "91", "lfg": True, "raid": False, "lfg_dungeon_id": 464,
                      "leader_guid": "7", "loot_method": 3,
                      "members": [{"guid": "4660", "name": "Selia"}, {"guid": "7", "name": "Bram"}]}
        self.world = SimpleNamespace(
            party=self.party, char_guid=7, lfg_queue=lfg_queue.LfgQueue(), emit=Mock(),
            resolve_target=lambda value: {"Selia": 4660, "Bram": 7, "4660": 4660}.get(value),
            group_uninvite=Mock(), send_packet=Mock(), play=SimpleNamespace(_wait=Mock()),
            map_id=960, client_catalog=SimpleNamespace(lookup=Mock(return_value={})),
        )
        self.party._set_roster(self.world, 0, self.group)

    def receive(self, *args, **kwargs):
        self.world.lfg_queue.receive(self.world, packets.VOTE_UPDATE, ByteReader(update(*args, **kwargs)))

    def command(self, line="lfg-vote", event="lfg_vote"):
        run_verb(self.world, None, line, strict=True)
        call = self.world.emit.call_args
        self.assertEqual(call.args[0], event)
        return json.loads(call.kwargs["data"])

    def test_reason_and_scoping(self):
        self.assertEqual(self.command()["status"], "unobserved")
        self.receive("暂时离开")
        vote = self.command("lfg-status", "lfg_status")["removal_vote"]
        self.assertEqual((vote["reason"], vote["target"], vote["target_guid"]), ("暂时离开", "Selia", "4660"))
        self.assertEqual((vote["yes"], vote["no"], vote["votes_needed"]), (1, 1, 3))
        self.assertEqual((vote["reported_seconds"], vote["remaining_seconds"]), (0, None))
        self.assertIsNone(self.command("lfg-status 12", "lfg_status")["removal_vote"])
        self.party._set_roster(self.world, 0, None)
        self.party._set_roster(self.world, 0, self.group)
        self.assertIsNone(self.command()["vote"])
        self.assertEqual(self.command("lfg-vote no")["status"], "no_active_vote")
        self.world.send_packet.assert_not_called()

    def test_start_requires_matched_party_and_another_member(self):
        for line in ("lfg-vote maybe", "lfg-vote start", "lfg-vote start Bram", "lfg-vote start Missing"):
            with self.assertRaises(ValueError):
                self.command(line)
        for change in ({"raid": True}, {"lfg": False}, {"lfg_dungeon_id": None}):
            self.party._set_roster(self.world, 0, dict(self.group, **change))
            with self.assertRaises(ValueError):
                self.command("lfg-vote start Selia")
        self.world.group_uninvite.assert_not_called()

    def test_uninvite_uses_the_existing_vote_in_a_matched_party(self):
        self.world.play._wait.side_effect = lambda *_: self.receive(choice="yes")
        result = self.command("uninvite Selia away from keyboard", "group_action")
        self.assertEqual((result["status"], result["target_guid"]), ("vote_started", "4660"))
        self.assertTrue(result["request_sent"])
        duplicate = self.command("uninvite Selia", "group_action")
        self.assertEqual(duplicate["status"], "vote_in_progress")
        self.assertFalse(duplicate["request_sent"])
        self.world.group_uninvite.assert_called_once_with(4660, "away from keyboard")

    def test_start_and_implicit_answer(self):
        self.world.play._wait.side_effect = lambda *_: self.receive(choice="yes")
        self.assertEqual(self.command("lfg-vote start Selia away from keyboard")["status"], "started")
        self.world.group_uninvite.assert_called_once_with(4660, "away from keyboard")
        self.assertEqual(self.command("lfg-vote start Selia")["status"], "vote_in_progress")
        self.assertEqual(self.command("lfg-vote yes")["status"], "already_answered")
        self.world.send_packet.assert_not_called()

    def test_rejection_is_fresh_and_has_detail(self):
        def rejected(*_):
            body = struct.pack("<IBIIQ", 1, 0, 24, 208, 0)
            self.party.receive(self.world, party.packets.PARTY_RESULT, ByteReader(body))
        self.world.play._wait.side_effect = rejected
        result = self.command("lfg-vote start Selia")
        self.assertEqual(result["status"], "rejected")
        self.assertEqual((result["result"]["reason"], result["result"]["detail"]), ("target_ineligible", 208))
        self.world.play._wait.side_effect = None
        self.assertEqual(self.command("lfg-vote start Selia")["status"], "unconfirmed")

    def test_unconfirmed_send_and_failed_vote(self):
        self.receive("")
        with self.assertRaises(ValueError):
            self.command("lfg-vote yes Bram")
        result = self.command("lfg-vote no Selia")
        self.assertEqual(result["status"], "unconfirmed")
        self.assertEqual(result["vote"]["pending_choice"], "no")
        self.assertIsNone(result["vote"]["my_vote"])
        self.assertEqual(self.command("lfg-vote yes")["status"], "already_sent")
        self.world.send_packet.assert_called_once_with(0x17BE, b"\x00")
        self.receive("", active=False, choice="no", total=4)
        self.assertEqual(self.command()["status"], "failed")
        self.assertEqual(self.command("lfg-vote no")["status"], "no_active_vote")

    def test_confirmed_answer_and_passed_vote_survives_target_leaving(self):
        self.receive()
        self.world.play._wait.side_effect = lambda *_: self.receive(choice="yes", active=False, yes=3, total=4)
        result = self.command("lfg-vote yes 4660")
        self.assertEqual((result["status"], result["vote"]["status"]), ("confirmed", "passed"))
        self.world.send_packet.assert_called_once_with(0x17BE, b"\x80")
        self.party._set_roster(self.world, 0, dict(self.group, members=self.group["members"][1:]))
        self.assertEqual(self.command()["vote"]["target"], "Selia")

    def test_local_expiry_never_decides_the_outcome(self):
        with patch("wowcli.gameplay.lfg_vote.time.monotonic", return_value=100) as clock:
            self.receive(seconds=21)
            clock.return_value = 110
            self.assertEqual(self.command()["vote"]["remaining_seconds"], 11)
            self.receive()
            clock.return_value = 231
            self.assertEqual(self.command()["status"], "expired_unconfirmed")
            self.assertEqual(self.command("lfg-vote yes")["status"], "no_active_vote")
            self.world.send_packet.assert_not_called()

    def test_reason_size_and_malformed_packets(self):
        for reason in ("a\x00b", "团" * 86):
            with self.assertRaises(ValueError):
                WorldClient.group_uninvite(self.world, 4660, reason)
        self.world.send_packet.assert_not_called()
        for payload in (update() + b"x", update(yes=3), update()[:-3]):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                packets.decode_vote(ByteReader(payload))
