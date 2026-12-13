import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import lfg_queue, lfg_queue_packets as packets


def proposal_packet(state=0, answer="pending"):
    bits = BitWriter()
    bits.bits(0b1100000000110, 13)
    bits.bits(2, 21)
    bits.bits(0b01001 if answer == "pending" else 0b01111 if answer == "accepted" else 0b01101, 5)
    bits.bits(0b00111, 5)
    bits.bits(0b00010, 5)
    return (bits.flush() + b"\x04" + struct.pack("<IBI", 0x01000001, state, 17)
            + b"\x44" + struct.pack("<5I", 44, 1700000000, 8, 4, 7)
            + b"\x1E\x00" + struct.pack("<I", 3) + b"\x00")


class LfgMatchTests(unittest.TestCase):
    def setUp(self):
        self.queue = lfg_queue.LfgQueue()
        self.world = SimpleNamespace(
            lfg_queue=self.queue, emit=Mock(), events=[], map_id=1,
            party=SimpleNamespace(group=None, removal_votes={}),
            play=SimpleNamespace(cross_map_arrival=None, teleport_arrival=None, pending_worldport=None),
            client_catalog=SimpleNamespace(lookup=lambda kind, key: {"name": "Wailing Caverns", "map_id": 43}),
            send_packet=Mock(), lfg_proposal_result=Mock(),
        )

    def _receive(self, opcode, payload):
        self.queue.receive(self.world, opcode, ByteReader(payload))

    def _run(self, verb, event):
        run_verb(self.world, None, verb, strict=True)
        call = self.world.emit.call_args
        self.assertEqual(call.args[0], event)
        return json.loads(call.kwargs["data"])

    def test_proposal_ack_round_trip_preserves_queue_and_wire_guids(self):
        proposal = packets.decode_proposal(ByteReader(proposal_packet()))
        self.assertEqual((proposal["id"], proposal["queue_id"], proposal["dungeon_id"], proposal["encounter_mask"]),
                         (44, 17, 1, 7))
        self.assertEqual(proposal["owner_guid"], "5")
        self.assertEqual(proposal["dungeon_guid"], str(0x1F45000001000001))
        self.assertEqual([(row["self"], row["answer"], row["roles"]) for row in proposal["players"]],
                         [(True, "pending", ["dps"]), (False, "accepted", ["healer"])])
        payload = packets.encode_proposal_reply(BitWriter(), proposal, True)
        self.assertEqual(payload, struct.pack("<4I", 44, 17, 3, 1700000000) + bytes.fromhex("a609001e00440004"))

    def test_server_answer_and_terminal_proposal_are_separate(self):
        self._receive(packets.PROPOSAL, proposal_packet())
        status = self._run("lfg-status 17", "lfg_status")
        self.assertEqual(status["proposals"][0]["name"], "Wailing Caverns")
        self.assertEqual(status["proposals"][0]["status"], "pending")

        def accept_reply(condition, timeout):
            self.assertFalse(condition())
            self._receive(packets.PROPOSAL, proposal_packet(answer="accepted"))
            return condition()

        self.world.play._wait = accept_reply
        response = self._run("lfg-accept auto", "lfg_proposal_response")
        self.assertEqual(response["status"], "accepted")
        self.assertEqual(response["proposal"]["status"], "pending")
        self.world.lfg_proposal_result.assert_called_once()
        repeated = self._run("lfg-accept 44", "lfg_proposal_response")
        self.assertEqual(repeated["status"], "already_answered")
        self.world.lfg_proposal_result.assert_called_once()

        self._receive(packets.PROPOSAL, proposal_packet(2, "accepted"))
        status = self._run("lfg-status 17", "lfg_status")
        self.assertEqual(status["proposals"], [])
        self.assertEqual(status["last_proposal"]["status"], "matched")
        self.assertEqual(self._run("lfg-accept auto", "lfg_proposal_response")["status"], "no_pending_proposal")

    def test_teleport_denial_and_completed_arrival(self):
        def denied(condition, timeout):
            self.assertFalse(condition())
            self._receive(packets.TELEPORT_DENIED, b"\x60")
            return condition()

        self.world.play._wait = denied
        denied_reply = self._run("lfg-teleport in", "lfg_teleport")
        self.assertEqual(denied_reply["status"], "denied")
        self.assertEqual(denied_reply["denial"], {"code": 6, "reason": "invalid_location"})

        self.world.party.group = {"guid": "32", "lfg": True, "lfg_dungeon_id": 1,
                                  "members": [{"guid": "20"}, {"guid": "21"}]}
        status = self._run("lfg-status", "lfg_status")
        self.assertEqual(status["dungeon"]["position"], "outside")

        def arrived(condition, timeout):
            self.assertFalse(condition())
            self.world.map_id = 43
            self.world.play.cross_map_arrival = {"map_id": 43, "position": (1, 2, 3), "kind": "cross_map"}
            self.world.play.teleport_arrival = {"map_id": 43, "position": (1, 2, 3.1), "kind": "same_map"}
            return condition()

        self.world.play._wait = arrived
        teleported = self._run("lfg-teleport in", "lfg_teleport")
        self.assertEqual(teleported["status"], "arrived")
        self.assertEqual(teleported["arrival"]["map_id"], 43)
        self.assertEqual(teleported["arrival"]["kind"], "cross_map")
        self.assertEqual(teleported["dungeon"]["position"], "inside")
        self.assertIsNone(teleported["denial"])
