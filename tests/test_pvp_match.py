import json
from types import SimpleNamespace
import unittest

from wowcli.cli import ByteReader
from wowcli.gameplay import pvp, pvp_scoreboard


BG_SCOREBOARD = bytes.fromhex("01010000075580000580780000000401000000020000000d00000005100400000300000003060900020100000300000007000000")
ARENA_RESULT = bytes.fromhex("0101a00007d5800001007800000004051004000003000000eeffffff030609000201000078050000b405000064050000a00500008a050000d205000000")
WS_INITIAL = bytes.fromhex("e9010000cd0c0000cd0c0000000018000000002d060000010000002e060000ffffffff0a060000")


class PvpPacketsTests(unittest.TestCase):
    def test_battleground_rows_include_honor_and_map_specific_objectives(self):
        result = pvp_scoreboard.decode(ByteReader(BG_SCOREBOARD), 489)
        self.assertFalse(result["finished"])
        self.assertIsNone(result["winner"])
        self.assertEqual(result["players"], [{
            "guid": "578431098682343937", "team": "alliance", "in_world": True, "healing_done": 120,
            "damage_done": 1040, "killing_blows": 3, "deaths": 1, "honorable_kills": 2,
            "bonus_honor": 13, "specialization_id": 258,
            "objectives": {"flag_captures": 3, "flag_returns": 7}, "objective_values": [3, 7],
        }])
        with self.assertRaisesRegex(ValueError, "trailer"):
            pvp_scoreboard.decode(ByteReader(BG_SCOREBOARD + b"\x00"), 489)

    def test_rated_arena_uses_its_own_score_layout_and_winner(self):
        result = pvp_scoreboard.decode(ByteReader(ARENA_RESULT), 559)
        self.assertEqual(result["winner"], "horde")
        self.assertTrue(result["finished"])
        self.assertEqual(result["players"][0]["rating_change"], -18)
        self.assertNotIn("deaths", result["players"][0])
        self.assertEqual(result["ratings"]["alliance"], {"new": 1400, "old": 1418, "mmr": 1380})
        self.assertEqual(result["ratings"]["horde"], {"new": 1460, "old": 1440, "mmr": 1490})

    def test_initial_state_keeps_signed_values_and_ignores_old_map(self):
        self.assertEqual(pvp.decode_initial_states(ByteReader(WS_INITIAL), 489), {1581: 0, 1582: 1, 1546: -1})
        self.assertIsNone(pvp.decode_initial_states(ByteReader(WS_INITIAL), 0))


class PvpMatchTests(unittest.TestCase):
    def setUp(self):
        self.emitted = []
        self.sent = []
        self.world = SimpleNamespace(
            map_id=489, events=[],
            emit=lambda event, data: self.emitted.append((event, json.loads(data))),
            send_packet=lambda opcode, body: self.sent.append((opcode, body)),
        )
        self.match = pvp.PvpMatch()

    def test_world_state_changes_do_not_claim_completion(self):
        self.match.receive_initial(self.world, ByteReader(WS_INITIAL))
        self.match.observe_world_state(self.world, 1581, 3)
        self.assertEqual(self.match.snapshot(self.world)["status"], "inside")
        self.assertEqual(self.emitted[-1], (
            "pvp_objective", {"map_id": 489, "field_id": 1581, "objective": "alliance_captures", "value": 3},
        ))

    def test_warsong_carrier_slot_clears_a_stale_pickup_value(self):
        self.match.receive_initial(self.world, ByteReader(WS_INITIAL))
        self.match.observe_world_state(self.world, 2339, 2)
        self.match.observe_world_state(self.world, 1546, 1)
        self.assertEqual(self.match.snapshot(self.world)["objectives"]["horde_flag_position"], 1)
        self.match.observe_world_state(self.world, 2339, 1)
        snapshot = self.match.snapshot(self.world)
        self.assertEqual(snapshot["world_states"][1546], 1)
        self.assertEqual(snapshot["objectives"]["horde_flag_position"], 0)
        self.match.observe_world_state(self.world, 2339, 2)
        self.assertEqual(self.emitted[-1][1]["objective"], "horde_flag_position")
        self.assertEqual(self.emitted[-1][1]["value"], 1)
        self.match.observe_world_state(self.world, 2339, 1)
        self.match.observe_world_state(self.world, 1546, -1)
        self.assertEqual(self.match.snapshot(self.world)["objectives"]["horde_flag_position"], -1)
        self.match.observe_world_state(self.world, 2339, 1)
        self.assertEqual(self.match.snapshot(self.world)["objectives"]["horde_flag_position"], 0)

    def test_arena_alive_counters_survive_an_initial_packet_without_them(self):
        self.world.map_id = 559
        self.match.observe_world_state(self.world, 0xE11, 2)
        self.match.observe_world_state(self.world, 0xE10, 1)
        initial = bytes.fromhex("2f0200000000000000000000000008") + bytes.fromhex("01000000f3090000")
        self.match.receive_initial(self.world, ByteReader(initial))
        self.assertEqual(self.match.snapshot(self.world)["objectives"], {"horde_alive": 1, "alliance_alive": 2})

    def test_ring_of_valor_uses_its_map_specific_team_slots(self):
        self.world.map_id = 618
        self.match.observe_world_state(self.world, 0xE10, 2)
        self.match.observe_world_state(self.world, 0xE11, 1)
        self.assertEqual(self.match.snapshot(self.world)["objectives"], {"alliance_alive": 2, "horde_alive": 1})

    def test_completed_arena_survives_leaving_and_is_emitted_once(self):
        self.world.map_id = 559
        self.match.execute(self.world, ["refresh"])
        self.assertEqual(self.emitted[-1][1]["refresh"], "awaiting_settlement")
        self.assertEqual(self.sent, [])
        for _ in range(2):
            self.match.receive_scoreboard(self.world, ByteReader(ARENA_RESULT))
        self.assertEqual(self.match.snapshot(self.world)["status"], "completed")
        self.assertEqual(self.world.events, [("pvp_completed", "horde")])
        self.match.reset()
        self.world.map_id = 0
        snapshot = self.match.snapshot(self.world)
        self.assertEqual(snapshot["status"], "outside")
        self.assertIsNone(snapshot["scoreboard"])
        self.assertEqual(snapshot["last_result"]["winner"], "horde")
