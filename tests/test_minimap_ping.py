import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import ByteReader, player_guid, run_verb
from wowcli.gameplay import minimap_ping, party


class MinimapPingTests(unittest.TestCase):
    def setUp(self):
        self.party = party.Party()
        self.peer = player_guid(2)
        self.party.rosters[1] = {"guid": "9", "slot": 1, "members": [
            {"name": "Me", "guid": str(player_guid(1))}, {"name": "Peer", "guid": str(self.peer)}]}
        play = SimpleNamespace(objs={self.peer: SimpleNamespace(kind="player")}, pending_worldport=None,
                               _wait=lambda check, timeout: check())
        self.w = SimpleNamespace(party=self.party, char_guid=player_guid(1), play=play, pos=(40, -12, 5),
                                 map_id=1, send_packet=Mock(), emit=Mock())

    def run_ping(self, args=""):
        run_verb(self.w, None, "minimap-ping " + args, strict=True)
        self.assertEqual(self.w.emit.call_args.args, ("minimap_ping_result",))
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def receive(self, x=11.5, y=-42.25, low=2):
        payload = struct.pack("<ffBBB", y, x, 0x90, 6, low ^ 1)
        self.party.receive(self.w, 0x168F, ByteReader(payload))

    def test_only_explicit_sends_use_server_y_x_order_and_active_slot(self):
        self.assertEqual(self.run_ping()["status"], "empty")
        self.w.send_packet.assert_not_called()
        self.assertEqual(self.run_ping("here")["status"], "sent")
        self.w.send_packet.assert_called_once_with(0x0837, struct.pack("<ffB", -12, 40, 1))
        self.run_ping("-5.5,22")
        self.w.send_packet.assert_called_with(0x0837, struct.pack("<ffB", 22, -5.5, 1))
        self.assertEqual(self.run_ping()["status"], "empty")
        self.w.play.pending_worldport = 1
        self.assertEqual(self.run_ping("here")["status"], "position_unavailable")
        self.party.rosters.clear()
        self.assertEqual(self.run_ping("here")["status"], "not_grouped")
        self.assertEqual(self.w.send_packet.call_count, 2)

    def test_new_broadcast_and_nearby_candidates_require_a_visible_sender(self):
        for i, x in enumerate((11.25, 11.75, 14.0), 20):
            self.w.play.objs[i] = SimpleNamespace(kind="go", guid=i, entry=1731,
                                                   position=lambda x=x: (x, -42.25, 8))
        self.receive()
        self.assertEqual(self.w.emit.call_args.args, ("minimap_ping",))
        result = self.run_ping()
        self.assertEqual((result["sender_guid"], result["sender"]), (str(self.peer), "Peer"))
        self.assertEqual((result["x"], result["y"], result["map_id"]), (11.5, -42.25, 1))
        self.assertEqual([o["guid"] for o in result["possible_objects"]], ["20", "21"])
        self.assertEqual(self.run_ping("wait=2")["status"], "timed_out")
        del self.w.play.objs[self.peer]
        self.w.play._wait = lambda check, timeout: self.receive()
        fresh = self.run_ping("wait=2")
        self.assertEqual(fresh["status"], "observed")
        self.assertIsNone(fresh["map_id"])
        self.assertEqual(fresh["possible_objects"], [])
        self.w.send_packet.assert_not_called()

    def test_ignore_nonmembers_and_clear_the_last_ping_on_departure(self):
        for sender in (1, 3):
            self.receive(low=sender)
        self.assertEqual(self.run_ping()["status"], "empty")
        self.receive()
        group = self.party.group
        roster = dict(group, leader_guid=group["members"][0]["guid"], loot_method=1, members=group["members"][:1])
        self.party._set_roster(self.w, 1, roster)
        self.assertEqual(self.run_ping()["status"], "empty")
        self.w.play._wait = lambda check, timeout: self.party._set_roster(self.w, 1, None)
        self.assertEqual(self.run_ping("wait=1")["status"], "group_changed")

    def test_reject_invalid_coordinates_and_malformed_replies(self):
        for args in ("1", "here 1", "nan,0", "1,inf", "0,20000", "wait=-1", "wait=inf", "wait=0"):
            with self.assertRaises(ValueError):
                self.run_ping(args)
        self.w.send_packet.assert_not_called()
        with self.assertRaises(ValueError):
            self.receive(float("nan"))
        with self.assertRaises(ValueError):
            minimap_ping.decode(ByteReader(bytes(12)))
