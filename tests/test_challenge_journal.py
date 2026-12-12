import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, PlayState
from wowcli.gameplay import challenge_journal as journal, challenge_mode, game_error


class ChallengeJournalPacketTests(unittest.TestCase):
    def test_native_leaderboard_guild_headers_and_realm_payload_first(self):
        bits = BitWriter()
        bits.bits(1, 19)
        bits.bits(1, 20)
        bits.bits(0b10110011, 8)
        bits.bits(1, 19)
        bits.bits(1, 20)
        bits.bits(0b11010011, 8)
        realm_member = bytes.fromhex("05060903") + struct.pack("<III", 7, 63, 8) + bytes.fromhex("04")
        realm_run = struct.pack("<IIIII", 1700000000, 7, 12, 72123, 3)
        guild_member = bytes.fromhex("05") + struct.pack("<II", 64, 7) + bytes.fromhex("0200") + struct.pack("<I", 8) + bytes.fromhex("0706")
        guild_run = struct.pack("<IIIII", 42, 2, 7, 93400, 1700000050)
        packet = struct.pack("<III", 1700000000, 1700000000, 1001) + bits.flush()
        result = journal.decode_leaders(ByteReader(packet + realm_member + realm_run + guild_member + guild_run))
        self.assertEqual(result["map_id"], 1001)
        realm, = result["realm_records"]
        guild, = result["guild_records"]
        self.assertEqual(realm, {
            "attempt_id": 12, "realm_id": 7, "elapsed_ms": 72123, "medal_id": 3, "completed_at_unix": 1700000000,
            "members": [{"guid": str(0x0807050004000200), "specialization_id": 63, "realm_id": 7, "virtual_realm_id": 8}],
        })
        self.assertEqual(guild, {
            "attempt_id": 42, "realm_id": 7, "elapsed_ms": 93400, "medal_id": 2, "completed_at_unix": 1700000050,
            "members": [{"guid": str(0x0007030604000001), "specialization_id": 64, "realm_id": 7, "virtual_realm_id": 8}],
        })

    def test_rewards_use_map_after_four_medal_amounts(self):
        bits = BitWriter()
        bits.bits(1, 21)
        bits.bits(4, 20)
        for _ in range(4):
            bits.bits(0, 21)
            bits.bits(0, 20)
        bits.bits(0, 20)
        packet = bits.flush() + struct.pack("<IIIII", 500, 900, 1500, 3000, 1001)
        rows = journal.decode_rewards(ByteReader(packet))
        self.assertEqual(rows, [{
            "map_id": 1001, "medals": [{"medal_id": i, "money_copper": value}
                                       for i, value in enumerate((500, 900, 1500, 3000))],
        }])
        with self.assertRaises(struct.error):
            journal.decode_rewards(ByteReader(packet[:-1]))


class ChallengeResetTests(unittest.TestCase):
    def setUp(self):
        self.mode = challenge_mode.ChallengeMode()
        self.world = SimpleNamespace(
            map_id=1001, dungeon_difficulty=8, char_guid=123, send_packet=Mock(),
            party=SimpleNamespace(group={"leader_guid": "123"}),
            scenario=SimpleNamespace(map_id=1001),
            play=SimpleNamespace(me=lambda: SimpleNamespace(unit_flags=0), is_dead=lambda: False),
        )

    def test_requires_fresh_scenario_in_same_map_after_worldport(self):
        def reload(ready, timeout):
            self.assertFalse(ready())
            self.mode.reset()
            self.world.scenario.map_id = None
            self.assertFalse(ready())
            self.world.scenario.map_id = 1001
            return ready()

        self.world.play._wait = reload
        self.assertEqual(self.mode._reset_challenge(self.world), {"map_id": 1001, "status": "reset"})
        self.world.send_packet.assert_called_once_with(challenge_mode.RESET, b"")
        self.assertFalse(self.mode.reset_pending)

    def test_blocks_nonleader_and_combat_before_sending(self):
        self.world.party.group["leader_guid"] = "456"
        self.assertEqual(self.mode._reset_challenge(self.world)["status"], "not_leader")
        self.world.party.group["leader_guid"] = "123"
        self.world.play.me = lambda: SimpleNamespace(unit_flags=challenge_mode.UNIT_FLAG_IN_COMBAT)
        self.assertEqual(self.mode._reset_challenge(self.world)["status"], "in_combat")
        self.world.send_packet.assert_not_called()

    def test_reset_times_out_without_a_fresh_challenge_and_exposes_game_error(self):
        self.world.play._wait = lambda ready, timeout: ready()
        self.assertEqual(self.mode._reset_challenge(self.world)["status"], "unconfirmed")

        def rejected(ready, timeout):
            receiver = PlayState(SimpleNamespace(challenge_mode=self.mode, emit=Mock()))
            receiver.on_packet(game_error.OPCODE, struct.pack("<IB", 490, 0))
            return ready()

        self.world.play._wait = rejected
        self.assertEqual(self.mode._reset_challenge(self.world),
                         {"map_id": 1001, "status": "in_combat", "error_code": 490})
