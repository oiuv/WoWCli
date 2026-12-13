import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import duels


A = cli.player_guid(3)
B = cli.player_guid(4)
FLAG = 0xF11000000000000F


def request(guid=A):
    return bytes([0x19, 0x11, 6, 0xF0, (guid & 255) ^ 1, 14, 17])


def winner(first, second, fled=False):
    a, b = first.encode(), second.encode()
    bits = (int(fled) << 15) | (len(a) << 9) | (len(b) << 3)
    realm = struct.pack("<I", 1)
    return struct.pack(">H", bits) + realm + a + realm + b


class DuelTests(unittest.TestCase):
    def setUp(self):
        w = cli.WorldClient.__new__(cli.WorldClient)
        w.events, w.char_name, w.char_guid = [], "Gorvash", B
        w.social = SimpleNamespace(names={A: "Kargan"}, resolve_names=Mock())
        w.group_members = {}
        w.send_packet, w.emit = Mock(), Mock()
        w.play = SimpleNamespace(objs={guid: cli.TrackedObject(guid, 4) for guid in (A, B)},
                                 _wait=lambda condition, timeout: condition())
        w.duels = duels.Duel(cli.UF_PLAYER_DUEL_ARBITER, cli.UF_PLAYER_DUEL_TEAM)
        self.w = w

    def receive(self, op, body=b""):
        self.w.duels.receive(self.w, op, cli.ByteReader(body))

    def execute(self, line):
        verb, *args = line.split()
        self.w.duels.execute(self.w, verb, args)
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def test_incoming_decline_clears_the_request_and_prevents_stale_replies(self):
        self.receive(duels.REQUESTED, request())
        status = self.execute("duel-state")
        self.assertEqual(status["status"], "incoming")
        self.assertEqual(status["opponent_guid"], str(A))
        self.assertEqual(status["arbiter_guid"], str(FLAG))
        self.w.send_packet.side_effect = lambda *args: self.receive(duels.COMPLETE, b"\0")
        result = self.execute("duel-accept decline")
        self.assertEqual(result["status"], "interrupted")
        self.assertEqual(result["duel"]["status"], "idle")
        self.assertFalse(self.execute("duel-accept")["request_sent"])
        self.w.send_packet.assert_called_once()

    def test_name_request_cannot_accept_itself_and_cancel_is_explicit(self):
        self.w.play._wait = lambda *args: self.receive(duels.REQUESTED, request(B))
        sent = self.execute("duel kargan")
        self.assertEqual(sent["status"], "requested")
        self.assertEqual(sent["duel"]["opponent_guid"], str(A))
        self.assertEqual(sent["duel"]["status"], "outgoing")
        self.assertFalse(self.execute("duel-accept")["request_sent"])
        self.assertFalse(self.execute("duel-forfeit")["request_sent"])
        self.assertFalse(self.execute("duel 3")["request_sent"])
        self.w.send_packet.assert_called_once()
        self.w.play._wait = lambda *args: self.receive(duels.COMPLETE, b"\0")
        self.assertEqual(self.execute("duel-cancel")["status"], "interrupted")

    def test_team_update_confirms_start_and_spectator_messages_never_set_our_winner(self):
        self.receive(duels.REQUESTED, request())
        self.w.send_packet.side_effect = lambda *args: self.receive(duels.COUNTDOWN, struct.pack("<I", 3000))
        self.assertEqual(self.execute("duel-accept")["status"], "accepted")
        self.w.duels.deadline = 0
        self.assertEqual(self.execute("duel-state")["status"], "countdown")
        self.assertFalse(self.execute("duel-accept decline")["request_sent"])
        fields = self.w.play.objs[B].fields
        fields[cli.UF_PLAYER_DUEL_TEAM] = 1
        self.assertEqual(self.execute("duel-state")["status"], "countdown")
        fields[cli.UF_PLAYER_DUEL_ARBITER] = FLAG & 0xFFFFFFFF
        fields[cli.UF_PLAYER_DUEL_ARBITER + 1] = FLAG >> 32
        self.assertEqual(self.execute("duel-state")["status"], "active")
        self.receive(duels.OUT_OF_BOUNDS)
        self.assertTrue(self.execute("duel-state")["out_of_bounds"])
        self.receive(duels.IN_BOUNDS)
        self.assertFalse(self.execute("duel-state")["out_of_bounds"])

        def finish(*args):
            self.receive(duels.COMPLETE, b"\x80")
            self.receive(duels.WINNER, winner("A", "B"))
            self.receive(duels.WINNER, winner("卡尔", "Gorvash", True))

        self.w.send_packet.side_effect = finish
        result = self.execute("duel-forfeit")
        self.assertEqual(result["status"], "lost")
        self.assertEqual(result["duel"]["last_result"]["winner"], "卡尔")
        self.receive(duels.WINNER, winner("Gorvash", "A"))
        self.assertEqual(self.execute("duel-state")["last_result"]["status"], "lost")

    def test_visibility_validation_and_realm_rejection(self):
        self.assertEqual(self.execute("duel 4")["status"], "self")
        self.assertEqual(self.execute("duel Missing")["status"], "not_visible")
        for invalid in ("duel", "duel A B", "duel-accept maybe", "duel-forfeit now", "duel-state x"):
            with self.assertRaises(ValueError):
                self.execute(invalid)
        self.w.send_packet.assert_not_called()
        self.w.play._wait = lambda *args: self.w.duels.cast_failed(7266, 82)
        result = self.execute("duel 3")
        self.assertEqual((result["status"], result["reason"]), ("rejected", "no_dueling"))
        self.w.play._wait = lambda *args: self.w.duels.cast_failed(7266, 50)
        self.assertEqual(self.execute("duel 3")["reason"], "line_of_sight")
        self.w.play._wait = lambda *args: self.w.duels.cast_failed(123, 13)
        self.assertEqual(self.execute("duel 3")["status"], "unconfirmed")

    def test_partial_packet_does_not_change_state(self):
        self.receive(duels.REQUESTED, request())
        with self.assertRaises((IndexError, struct.error)):
            self.receive(duels.REQUESTED, request()[:-1])
        self.assertEqual(self.execute("duel-state")["status"], "incoming")
        with self.assertRaises(ValueError):
            self.receive(duels.WINNER, winner("Kargan", "Gorvash")[:-1])
