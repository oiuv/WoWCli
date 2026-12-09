import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader, packed_guid
from wowcli.gameplay import guild_charter, guild_charter_packets as wire


CHARTER = 0x4000000000000011
OWNER = 0x0700000000000002
SIGNER = 0x0700000000000003


class CharterPacketTests(unittest.TestCase):
    def test_details_exposes_realm_signature_requirement(self):
        name = b"Silver Wardens"
        bits = BitWriter()
        bits.bit(True)
        bits.bits(0, 60)
        bits.bits(0, 2)
        bits.bits(0, 12)
        bits.bits(0b11000, 5)
        bits.bits(len(name), 7)
        bits.bit(False)
        body = (struct.pack("<I", 17) + bits.flush() + bytes(4) + name
                + struct.pack("<IIII", 0, 4, 0, 3) + bytes.fromhex("0603")
                + struct.pack("<IIIHI", 0, 0, 1700000000, 0, 0) + bytes(16))
        self.assertEqual(wire.decode_details(ByteReader(body)), {
            "charter_id": 17, "found": True, "owner_guid": str(OWNER), "guild_name": "Silver Wardens",
            "type": 4, "required_signatures": 3, "reported_deadline_unix": 1700000000,
        })

    def test_signature_window_preserves_both_full_guids_and_signers(self):
        bits = BitWriter()
        for bit in (0, 0, 0, 0, 1, 1, 0, 0, 0, 1, 1, 0, 0, 0, 0):
            bits.bit(bit)
        bits.bits(1, 21)
        bits.bits(0x50, 8)
        bits.bit(False)
        body = bits.flush() + bytes.fromhex("0206") + struct.pack("<II", 1, 17) + bytes.fromhex("41060310")
        with patch.object(guild_charter, "emit_data") as emit:
            mode = guild_charter.GuildCharter()
            world = SimpleNamespace(char_guid=SIGNER, play=SimpleNamespace(inventory=lambda: []))
            mode.receive(world, wire.SIGNATURES, ByteReader(body))
            self.assertEqual(mode.offers[CHARTER], {"charter_guid": str(CHARTER), "signatures": [str(SIGNER)]})
            self.assertIsNone(mode.signatures)
            self.assertEqual(emit.call_args.args[1], "guild_charter_offer")
        inventory = SimpleNamespace(inventory=lambda: [(255, 24, CHARTER, 5863, 1)])
        mode.receive(SimpleNamespace(char_guid=OWNER, play=inventory), wire.SIGNATURES, ByteReader(body))
        self.assertEqual(mode.signatures["signatures"], [str(SIGNER)])

    def test_request_guid_encodes_counter_for_query_only(self):
        query = wire.request_guid(packed_guid, wire.QUERY, CHARTER)
        sign = wire.request_guid(packed_guid, wire.SIGN, CHARTER)
        turn = wire.request_guid(packed_guid, wire.TURN_IN, CHARTER)
        self.assertEqual(query, bytes.fromhex("11000000141041"))
        self.assertEqual(sign, bytes.fromhex("00214110"))
        self.assertEqual(turn, bytes.fromhex("141041"))


class CharterFlowTests(unittest.TestCase):
    def test_short_or_misconfigured_petition_never_sends_turn_in(self):
        world = SimpleNamespace(send_packet=Mock())
        mode = guild_charter.GuildCharter()
        details = {"signatures": [str(SIGNER)], "required_signatures": 2, "maximum_signatures": 4}
        result = mode._turn_in(world, packed_guid, (), 0, "guild-charter-turn-in", [], CHARTER, details)
        self.assertEqual(result, {"status": "needs_signatures", "signature_count": 1, "required_signatures": 2})
        details["required_signatures"] = 9
        result = mode._turn_in(world, packed_guid, (), 0, "guild-charter-turn-in", [], CHARTER, details)
        self.assertEqual(result["status"], "realm_signature_limit")
        world.send_packet.assert_not_called()

    def test_decline_clears_only_the_selected_offer(self):
        world = SimpleNamespace(send_packet=Mock())
        mode = guild_charter.GuildCharter()
        mode.offers = {CHARTER: {}, CHARTER + 1: {}}
        result = mode._respond(world, packed_guid, CHARTER, signing=False)
        self.assertEqual(result["status"], "decline_sent")
        self.assertEqual(set(mode.offers), {CHARTER + 1})
        world.send_packet.assert_called_once_with(wire.DECLINE, wire.request_guid(packed_guid, wire.DECLINE, CHARTER))
