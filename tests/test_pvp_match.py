import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader, _session_budget
from wowcli.gameplay import pvp, pvp_alterac, pvp_bases, pvp_capture, pvp_conquest, pvp_ctf, pvp_deepwind, pvp_eye, pvp_mine_actions, pvp_mines, pvp_orb, pvp_scoreboard, pvp_temple, start_timer


BG_SCOREBOARD = bytes.fromhex("01010000075580000580780000000401000000020000000d00000005100400000300000003060900020100000300000007000000")
ARENA_RESULT = bytes.fromhex("0101a00007d5800001007800000004051004000003000000eeffffff030609000201000078050000b405000064050000a00500008a050000d205000000")
WS_INITIAL = bytes.fromhex("e9010000cd0c0000cd0c0000000018000000002d060000010000002e060000ffffffff0a060000")


TOK_TWO_CARRIERS = (bytes.fromhex("00002a0a00") + struct.pack("<BBfBfB", 0x35, 1, 74.5, 0x13, 165.25, 3)
                    + struct.pack("<BBfBfB", 0x79, 2, -30.25, 0x57, 145.0, 2))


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
        self.assertEqual(pvp.decode_initial_states(ByteReader(WS_INITIAL), 489), (3277, {1581: 0, 1582: 1, 1546: -1}))
        self.assertIsNone(pvp.decode_initial_states(ByteReader(WS_INITIAL), 0))


class PvpMatchTests(unittest.TestCase):
    def setUp(self):
        self.emitted = []
        self.sent = []
        self.world = SimpleNamespace(
            map_id=489, events=[], pos=(10, 20, 30), char_guid=1,
            play=SimpleNamespace(objs={}, combat=SimpleNamespace(auras={})),
            emit=lambda event, data: self.emitted.append((event, json.loads(data))),
            send_packet=lambda opcode, body: self.sent.append((opcode, body)),
        )
        self.match = pvp.PvpMatch()

    def test_start_countdown_tracks_realm_updates_and_expires(self):
        self.world.pvp_match = self.match
        with patch.object(pvp.time, "monotonic", return_value=100):
            start_timer.receive(self.world, ByteReader(struct.pack("<III", 120, 110, start_timer.PVP)))
        self.assertEqual(self.emitted[-1], ("pvp_start_countdown", {
            "map_id": 489, "duration_ms": 120000, "remaining_ms": 110000,
        }))
        self.assertEqual(self.world.events[-1][0], "pvp_start_countdown")
        with patch.object(pvp.time, "monotonic", return_value=102.5):
            self.assertEqual(self.match.snapshot(self.world)["start_countdown"]["remaining_ms"], 107500)
            start_timer.receive(self.world, ByteReader(struct.pack("<III", 60, 59, start_timer.PVP)))
        with patch.object(pvp.time, "monotonic", return_value=161.5):
            self.assertIsNone(self.match.snapshot(self.world)["start_countdown"])
        self.match.reset()
        self.assertIsNone(self.match.start_countdown)

    def test_battleground_score_maps_have_named_live_objectives(self):
        for map_id in pvp.BATTLEGROUND_MAPS:
            with self.subTest(map_id=map_id):
                self.world.map_id = map_id
                self.match.reset()
                fields = pvp._fields(map_id)
                self.assertTrue(fields)
                self.match.world_states.update(dict.fromkeys(fields, 1))
                snapshot = self.match.snapshot(self.world)
                self.assertEqual(snapshot["mode"], "battleground")
                self.assertTrue(set(fields.values()).issubset(snapshot["objectives"]))

    def test_world_state_changes_do_not_claim_completion(self):
        self.match.receive_initial(self.world, ByteReader(WS_INITIAL))
        self.match.observe_world_state(self.world, 1581, 3)
        self.assertEqual(self.match.snapshot(self.world)["status"], "inside")
        self.assertEqual(self.emitted[-1], (
            "pvp_objective", {"map_id": 489, "field_id": 1581, "objective": "alliance_captures", "value": 3},
        ))

    def test_capture_banner_matches_the_point_and_current_realm_icon(self):
        self.world.map_id = 761
        position = pvp_bases.BANNER_POSITIONS[761]["waterworks"]
        self.world.pos = position
        self.world.play.objs = {
            guid: SimpleNamespace(guid=guid, kind="go", entry=entry, position=lambda: position)
            for guid, entry in ((11, 208780), (12, 180058), (13, 180059), (14, 180101))
        }
        self.match.observe_world_state(self.world, 1782, 1)
        self.assertEqual(self.match.snapshot(self.world)["capture_banners"], [
            {"point": "waterworks", "state": "alliance_controlled", "guid": "12",
             "position": list(position), "distance": 0},
        ])

    def test_conquest_flags_follow_icons_and_keep_gates(self):
        self.world.map_id = pvp_conquest.MAP_ID
        self.world.play.objs = {
            guid: SimpleNamespace(guid=guid, kind="go", entry=entry, position=lambda: self.world.pos)
            for guid, entry in ((11, 195157), (12, 195154), (13, 195393), (14, 195154))
        }
        self.world.play.objs[14].kind = "unit"
        for field in (4305, 4345, 4317, 4319, 4318):
            self.match.observe_world_state(self.world, field, 1)

        banners = self.match.snapshot(self.world)["capture_banners"]
        self.assertEqual([(b["point"], b["guid"], b["state"], b["locked"]) for b in banners], [
            ("docks", "12", "alliance_contested", False),
            ("horde_keep", "13", "horde_controlled", True),
        ])
        self.match.observe_world_state(self.world, 4320, 1)
        self.assertFalse(self.match.snapshot(self.world)["capture_banners"][-1]["locked"])

    def test_conquest_capture_waits_for_enemy_keep_gate_to_be_breached(self):
        self.world.map_id = pvp_conquest.MAP_ID
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        self.world.play = SimpleNamespace(is_dead=lambda: False, vehicle=False,
                                          flight=SimpleNamespace(airborne=False))
        for field in (4345, 4317, 4319, 4318):
            self.match.observe_world_state(self.world, field, 1)
        self.match.scoreboard = {"finished": False, "players": [{"guid": "1", "team": "alliance"}]}
        with patch.object(self.match, "refresh_scoreboard", return_value=True):
            pvp_capture.execute(self.world, ["horde-keep"])
        self.assertEqual(self.emitted[-1], ("pvp_capture_result", {
            "status": "banner_locked", "state": "horde_controlled", "team": "alliance",
            "point": "horde_keep", "map_id": 628,
        }))

    def test_capture_recognizes_own_point_before_the_new_banner_appears(self):
        self.world.map_id = 529
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        self.world.play = SimpleNamespace(objs={}, is_dead=lambda: False, vehicle=False,
                                          flight=SimpleNamespace(airborne=False))
        self.match.objective_icons = {"blacksmith": "alliance_controlled"}
        self.match.scoreboard = {"finished": False, "players": [{"guid": "1", "team": "alliance"}]}
        with patch.object(self.match, "refresh_scoreboard", return_value=True):
            pvp_capture.execute(self.world, ["blacksmith"])
        self.assertEqual(self.emitted[-1], ("pvp_capture_result", {
            "status": "already_held", "state": "alliance_controlled", "team": "alliance",
            "point": "blacksmith", "map_id": 529,
        }))

    def test_capture_does_not_report_personal_credit_from_a_point_change_alone(self):
        self.world.map_id = 529
        self.world.pos = pvp_bases.BANNER_POSITIONS[529]["blacksmith"]
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        flag = SimpleNamespace(guid=11, kind="go", entry=180088, position=lambda: self.world.pos)
        self.world.play = SimpleNamespace(objs={11: flag}, is_dead=lambda: False, vehicle=False,
                                          flight=SimpleNamespace(airborne=False),
                                          walk_to=lambda *_, **__: "ok", _wait=lambda check, _: check())
        self.match.objective_icons = {"blacksmith": "neutral"}
        self.match.scoreboard = {"finished": False, "players": [
            {"guid": "1", "team": "alliance", "objectives": {"bases_assaulted": 0, "bases_defended": 0}},
        ]}

        def opening(_world, spell, guid, _timeout):
            self.assertEqual((spell, guid), (21651, 11))
            self.match.objective_icons["blacksmith"] = "alliance_contested"
            return {"status": "executed"}

        self.world.casts = SimpleNamespace(run=opening)
        with patch.object(self.match, "refresh_scoreboard", return_value=True):
            pvp_capture.execute(self.world, ["blacksmith"])
        event, result = self.emitted[-1]
        self.assertEqual(event, "pvp_capture_result")
        self.assertEqual(result["status"], "score_unconfirmed")
        self.assertEqual(result["state"], "alliance_contested")

    def test_old_capture_command_reports_unreachable_if_its_banner_despawns(self):
        self.world.map_id = 529
        self.world.pos = pvp_bases.BANNER_POSITIONS[529]["blacksmith"]
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        flag = SimpleNamespace(guid=11, kind="go", entry=180088, position=lambda: self.world.pos)
        self.match.objective_icons = {"blacksmith": "neutral"}
        self.match.scoreboard = {"finished": False, "players": [{"guid": "1", "team": "alliance"}]}

        def walk_to(*_args, **_options):
            self.world.play.objs.clear()
            return "ok"

        self.world.play = SimpleNamespace(objs={11: flag}, is_dead=lambda: False, vehicle=False,
                                          flight=SimpleNamespace(airborne=False),
                                          walk_to=walk_to, _wait=lambda check, _: check())
        with patch.object(self.match, "refresh_scoreboard", return_value=True):
            pvp_capture.execute(self.world, ["blacksmith"])
        self.assertEqual(self.emitted[-1][1]["status"], "banner_unreachable")

    def test_named_deepwind_capture_clicks_the_correct_mine_and_checks_mine_credit(self):
        self.world.map_id = pvp_deepwind.MAP_ID
        self.world.pos = pvp_deepwind.MINE_POSITIONS["central_mine"]
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        self.match.objective_icons = dict.fromkeys(pvp_deepwind.MINE_POSITIONS, "neutral")

        def unit(guid, name):
            position = pvp_deepwind.MINE_POSITIONS[name]
            return SimpleNamespace(guid=guid, kind="unit", entry=53194, alive=lambda: True,
                                   position=lambda: position)

        def walk_to(position, *_args, **_options):
            self.world.pos = position()
            return "ok"

        self.world.play = SimpleNamespace(
            objs={11: unit(11, "central_mine"), 12: unit(12, "goblin_mine")},
            is_dead=lambda: False, vehicle=False, flight=SimpleNamespace(airborne=False),
            walk_to=walk_to, _wait=lambda check, _: check(),
        )
        self.match.scoreboard = {"finished": False, "players": [
            {"guid": "1", "team": "horde", "objectives": {"mines_assaulted": 0}},
        ]}

        def spellclick(guid):
            self.assertEqual(guid, 12)
            self.match.objective_icons["goblin_mine"] = "horde_contested"
            self.match.scoreboard = {"finished": False, "players": [
                {"guid": "1", "team": "horde", "objectives": {"mines_assaulted": 1}},
            ]}

        self.world.spellclick = spellclick
        with patch.object(self.match, "refresh_scoreboard", return_value=True):
            pvp_capture.execute(self.world, ["goblin-mine"])
        self.assertEqual(self.emitted[-1], ("pvp_capture_result", {
            "status": "assaulted", "point": "goblin_mine", "team": "horde", "map_id": 1105,
            "previous_state": "neutral", "state": "horde_contested", "target_guid": "12",
        }))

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

    def test_twin_peaks_shared_world_states_track_both_flags_scores_and_timer(self):
        self.world.map_id = 726
        states = ((0, 1545), (0, 1546), (0, 1581), (0, 1582), (3, 1601), (0, 4247))
        header = struct.pack("<III", 726, 0, 0) + (len(states) << 3).to_bytes(3, "big")
        initial = header + b"".join(struct.pack("<iI", *pair) for pair in states)
        self.match.receive_initial(self.world, ByteReader(initial))
        self.assertEqual(self.emitted[-1][1]["objectives"], {
            "alliance_flag_position": 0, "horde_flag_position": 0, "alliance_captures": 0,
            "horde_captures": 0, "capture_limit": 3, "match_timer_visible": 0,
        })
        for field, value in ((4247, 1), (4248, 25), (2338, 2), (1545, 1), (2339, 2),
                             (1546, 1), (2338, 1), (1582, 1)):
            self.match.observe_world_state(self.world, field, value)
        self.assertEqual(self.match.snapshot(self.world)["objectives"], {
            "alliance_flag_position": 0, "horde_flag_position": 1, "alliance_captures": 0,
            "horde_captures": 1, "capture_limit": 3, "match_timer_visible": 1,
            "match_minutes_remaining": 25,
        })

    def test_team_flag_carriers_use_server_teams_and_clear_independently(self):
        for map_id in (489, 726):
            with self.subTest(map_id=map_id):
                self.match.reset()
                self.world.map_id = map_id
                self.match.receive_carrier_positions(self.world, ByteReader(TOK_TWO_CARRIERS))
                carriers = self.match.snapshot(self.world)["flag_carriers"]
                self.assertEqual([(row["team"], row["flag_owner"], row["position"]) for row in carriers], [
                    ("alliance", "horde", [165.25, 74.5]),
                    ("horde", "alliance", [145.0, -30.25]),
                ])
                self.assertEqual(self.emitted[-1], (
                    "pvp_flag_carriers", {"map_id": map_id, "carriers": carriers},
                ))
                self.match.observe_world_state(self.world, 1546, -1)
                self.assertEqual(self.match.snapshot(self.world)["flag_carriers"], carriers[1:])
                self.match.receive_carrier_positions(self.world, ByteReader(b"\x00\x00\x00"))
                self.assertEqual(self.match.snapshot(self.world)["flag_carriers"], [])

                self.match.receive_carrier_positions(self.world, ByteReader(TOK_TWO_CARRIERS))
                with patch.object(pvp_scoreboard, "decode", return_value={"finished": True, "winner": "alliance"}):
                    self.match.receive_scoreboard(self.world, ByteReader(b""))
                self.match.receive_carrier_positions(self.world, ByteReader(TOK_TWO_CARRIERS))
                self.assertEqual(self.match.snapshot(self.world)["flag_carriers"], [])
                self.match.reset()
                self.world.map_id = 0
                self.assertNotIn("flag_carriers", self.match.snapshot(self.world))

    def test_flag_objects_report_only_visible_interaction_targets_on_each_map(self):
        def gameobject(guid, entry, position, kind="go"):
            return SimpleNamespace(guid=guid, kind=kind, entry=entry, position=lambda: position)

        self.world.play.objs = {
            9: gameobject(9, 179830, (13, 24, 30)),
            7: gameobject(7, 179786, (10, 20, 31)),
            6: gameobject(6, 179785, None),
            5: gameobject(5, 179831, (10, 20, 30), kind="unit"),
            3: gameobject(3, 184142, (10, 22, 30)),
            2: gameobject(2, 184493, (10, 20, 30)),
        }
        for map_id in (489, 726):
            with self.subTest(map_id=map_id):
                self.world.map_id = map_id
                self.assertEqual(self.match.snapshot(self.world)["flag_objects"], [
                    {"flag_owner": "horde", "status": "dropped", "guid": "7", "entry": 179786,
                     "position": [10, 20, 31], "distance": 1.0},
                    {"flag_owner": "alliance", "status": "at_base", "guid": "9", "entry": 179830,
                     "position": [13, 24, 30], "distance": 5.0},
                ])
        self.world.map_id = 566
        self.assertEqual(self.match.snapshot(self.world)["flag_objects"], [
            {"flag_owner": "neutral", "status": "dropped", "guid": "3", "entry": 184142,
             "position": [10, 22, 30], "distance": 2.0},
        ])
        del self.world.play.objs[3]
        self.assertEqual(self.match.snapshot(self.world)["flag_objects"], [])
        self.world.map_id = 0
        self.assertNotIn("flag_objects", self.match.snapshot(self.world))

    def test_team_flag_respawn_sound_clears_a_single_dropped_flag(self):
        for map_id in (489, 726):
            with self.subTest(map_id=map_id):
                self.match.reset()
                self.world.map_id = map_id
                self.match.observe_world_state(self.world, 1545, -1)
                self.match.observe_world_state(self.world, 1546, 0)
                self.match.receive_sound(self.world, ByteReader(struct.pack("<BI", 0, 8232)))
                snapshot = self.match.snapshot(self.world)
                self.assertEqual(snapshot["objectives"]["alliance_flag_position"], 0)
                self.assertEqual(snapshot["world_states"][1545], -1)
                self.assertEqual(self.emitted[-1][1]["sound_id"], 8232)
                self.match.observe_world_state(self.world, 1545, -1)
                self.match.observe_world_state(self.world, 1546, -1)
                self.match.receive_sound(self.world, ByteReader(struct.pack("<BI", 0, 8232)))
                objectives = self.match.snapshot(self.world)["objectives"]
                self.assertEqual(objectives["alliance_flag_position"], -1)
                self.assertEqual(objectives["horde_flag_position"], -1)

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

    def test_capture_points_use_names_from_the_active_map(self):
        for map_id, first_point, second_point in (
            (529, "stables", "blacksmith"),
            (761, "lighthouse", "waterworks"),
        ):
            with self.subTest(map_id=map_id):
                self.match.reset()
                self.world.map_id = map_id
                for field, value in ((1842, 1), (1846, 1), (1776, 0), (1779, 0), (1780, 1600)):
                    self.match.observe_world_state(self.world, field, value)
                objectives = self.match.snapshot(self.world)["objectives"]
                self.assertEqual(objectives, {
                    first_point: "neutral", second_point: "neutral", "alliance_resources": 0,
                    "alliance_bases": 0, "resource_limit": 1600,
                })
                before = len(self.emitted)
                self.match.observe_world_state(self.world, 1842, 0)
                self.assertEqual(len(self.emitted), before)
                self.assertEqual(self.match.snapshot(self.world)["objectives"][first_point], "neutral")
                self.match.observe_world_state(self.world, 1769, 1)
                self.match.observe_world_state(self.world, 1769, 0)
                self.match.observe_world_state(self.world, 1768, 1)
                self.match.observe_world_state(self.world, 1778, 1)
                self.match.observe_world_state(self.world, 1777, 10)
                self.assertEqual([data["value"] for event, data in self.emitted[before:]],
                                 ["alliance_contested", "horde_controlled", 1, 10])
                self.assertEqual(self.match.snapshot(self.world)["objectives"][first_point], "horde_controlled")

    def test_initial_gilneas_snapshot_can_omit_an_occupied_point_icon(self):
        self.world.map_id = 761
        # Waterworks is occupied. This realm's initial list includes the count and only contested icons.
        states = ((1, 1842), (0, 1846), (1, 1845), (0, 1784), (0, 1785), (1, 1779))
        header = struct.pack("<III", 761, 0, 0) + (len(states) << 3).to_bytes(3, "big")
        snapshot = header + b"".join(struct.pack("<iI", *pair) for pair in states)
        self.match.receive_initial(self.world, ByteReader(snapshot))
        self.assertEqual(self.emitted[-1][1]["objectives"], {
            "alliance_bases": 1, "lighthouse": "neutral", "mine": "neutral",
        })
        self.match.observe_world_state(self.world, 1782, 1)
        self.assertEqual(self.match.snapshot(self.world)["objectives"]["waterworks"], "alliance_controlled")

    def test_eye_of_the_storm_tower_slots_and_local_capture_bar(self):
        self.world.map_id = 566
        for field, value in ((2728, 1), (2728, 0), (2729, 1), (2732, 1), (2752, 1),
                             (2753, 1), (2749, 5), (2718, 1), (2719, 30), (2720, 40)):
            self.match.observe_world_state(self.world, field, value)

        objectives = self.match.snapshot(self.world)["objectives"]
        self.assertEqual(objectives, {
            "mage_tower": "horde_controlled", "draenei_ruins": "alliance_controlled",
            "alliance_bases": 1, "horde_bases": 1, "alliance_resources": 5,
            "capture_bar_visible": 1, "capture_bar_progress": 30, "capture_bar_neutral_width": 40,
        })

    def test_silvershard_switch_returns_the_route_from_the_realm_aura(self):
        self.world.map_id = pvp_mines.MAP_ID
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        track = pvp_mines.SWITCHES["east"]
        self.world.pos = track.approach
        spell_ids = {pvp_mines.SWITCH_CLOSED}
        obj = SimpleNamespace(guid=7, kind="unit", entry=pvp_mines.SWITCH_ENTRY,
                              position=lambda: track.position)
        combat = SimpleNamespace(snapshot=lambda _: {
            "auras": [{"spell_id": spell} for spell in spell_ids], "aura_baseline_received": True,
        })
        self.world.play = SimpleNamespace(objs={7: obj}, combat=combat, is_dead=lambda: False,
                                          vehicle=False, flight=SimpleNamespace(airborne=False),
                                          walk_to=lambda *a, **kw: "ok", _wait=lambda check, _: check())

        def switch(guid):
            self.assertEqual(guid, 7)
            spell_ids.clear()
            spell_ids.add(pvp_mines.SWITCH_OPEN)

        self.world.spellclick = switch
        self.assertEqual(self.match.snapshot(self.world)["mine_switches"][0]["route"], "diamond")
        pvp_mine_actions.execute(self.world, "pvp-switch", ["east", "lava"], 1)
        self.assertEqual(self.emitted[-1][1]["status"], "switched")
        self.assertEqual(self.emitted[-1][1]["route"], "lava")
        self.assertEqual(self.emitted[-1][1]["previous_route"], "diamond")

    def test_silvershard_cart_delivery_requires_personal_credit_at_its_depot(self):
        self.world.map_id = pvp_mines.MAP_ID
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        self.world.pos = pvp_mines.DEPOTS["waterfall"]
        obj = SimpleNamespace(guid=7, kind="unit", entry=60379, position=lambda: self.world.pos)
        combat = SimpleNamespace(snapshot=lambda _: {"auras": [{"spell_id": 116086}]})
        self.world.play = SimpleNamespace(objs={7: obj}, combat=combat, is_dead=lambda: False,
                                          vehicle=False, flight=SimpleNamespace(airborne=False))
        personal = {"guid": "1", "team": "alliance", "objectives": {"mine_cart_captures": 0}}
        credited = dict(personal, objectives={"mine_cart_captures": 1})
        with patch.object(pvp_scoreboard, "refresh_player", side_effect=(personal, credited)):
            pvp_mine_actions.execute(self.world, "pvp-cart", ["2"], 1)
        self.assertEqual(self.emitted[-1], ("pvp_mine_cart_result", {
            "cart": 2, "cart_guid": "7", "team": "alliance", "owner": "alliance", "status": "delivered",
            "depot": "waterfall", "mine_cart_captures": 1, "map_id": 727,
        }))

    def test_named_orb_uses_visible_object_and_requires_personal_credit(self):
        self.world.map_id = pvp_temple.MAP_ID
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        orange = pvp_temple.ORBS["orange_orb"]
        self.world.pos = orange.position
        self.match.world_states = {orb.world_field: 1 for orb in pvp_temple.ORBS.values()}
        target = SimpleNamespace(kind="go", entry=orange.entry, guid=11, position=lambda: orange.position)
        self.world.play = SimpleNamespace(objs={11: target}, is_dead=lambda: False, vehicle=False,
                                          flight=SimpleNamespace(airborne=False),
                                          combat=SimpleNamespace(auras={}), walk_to=lambda *a, **kw: "ok",
                                          _wait=lambda check, _: check())
        self.match.scoreboard = {"finished": False, "players": [
            {"guid": "1", "team": "alliance", "objectives": {"orb_handles": 0}},
        ]}

        def use(guid):
            self.assertEqual(guid, 11)
            self.match.world_states[orange.world_field] = 0
            self.world.play.combat.auras = {1: {0: (0, {"spell_id": orange.aura})}}
            self.match.scoreboard["players"] = [
                {"guid": "1", "team": "alliance", "objectives": {"orb_handles": 1}},
            ]

        self.world.gameobject_use = use
        self.assertEqual(self.match.snapshot(self.world)["orb_objects"], [
            {"orb": "orange_orb", "entry": orange.entry, "guid": "11",
             "position": list(orange.position), "distance": 0},
        ])
        with patch.object(self.match, "refresh_scoreboard", return_value=True):
            pvp_orb.execute(self.world, ["orange"])
        self.assertEqual(self.emitted[-1], ("pvp_orb_result", {
            "status": "picked_up", "orb": "orange_orb", "map_id": 998,
            "orb_guid": "11", "team": "alliance", "orb_handles": 1,
        }))
        self.assertEqual(self.match.snapshot(self.world)["orb_objects"], [])
        pvp_orb.execute(self.world, ["blue"])
        self.assertEqual(self.emitted[-1][1], {
            "status": "already_carrying", "orb": "blue_orb", "map_id": 998, "held_orb": "orange_orb",
        })

    def test_named_orb_does_not_claim_someone_elses_pickup(self):
        self.world.map_id = pvp_temple.MAP_ID
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        blue = pvp_temple.ORBS["blue_orb"]
        self.world.pos = blue.position
        target = SimpleNamespace(kind="go", entry=blue.entry, guid=11, position=lambda: blue.position)
        self.world.play = SimpleNamespace(objs={11: target}, is_dead=lambda: False, vehicle=False,
                                          flight=SimpleNamespace(airborne=False),
                                          combat=SimpleNamespace(auras={}), walk_to=lambda *a, **kw: "ok",
                                          _wait=lambda check, _: check())
        self.match.world_states[blue.world_field] = 1
        self.match.scoreboard = {"finished": False, "players": [
            {"guid": "1", "team": "alliance", "objectives": {"orb_handles": 0}},
        ]}

        def someone_else_takes_the_orb(_guid):
            self.match.world_states[blue.world_field] = 0
            self.match.orb_carriers = [{"guid": "2", "orb": "blue_orb"}]

        self.world.gameobject_use = someone_else_takes_the_orb
        with patch.object(self.match, "refresh_scoreboard", return_value=True):
            pvp_orb.execute(self.world, ["blue_orb"])
        self.assertEqual(self.emitted[-1][1]["status"], "orb_taken")

    def test_ctf_return_requires_the_personal_flag_return_counter(self):
        self.world.map_id = 489
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        self.match.flag_positions = {1545: -1}
        flag = SimpleNamespace(kind="go", entry=179785, guid=11, position=lambda: self.world.pos)
        self.world.play = SimpleNamespace(objs={11: flag}, is_dead=lambda: False, vehicle=False,
                                          flight=SimpleNamespace(airborne=False),
                                          combat=SimpleNamespace(auras={}), walk_to=lambda *a, **kw: "ok",
                                          _wait=lambda check, _: check())
        baseline = {"guid": "1", "team": "alliance", "objectives": {"flag_returns": 0}}

        def respawn_without_personal_credit(guid):
            self.assertEqual(guid, 11)
            self.world.play.objs.clear()
            self.match.flag_positions[1545] = 0

        self.world.gameobject_use = respawn_without_personal_credit
        with patch.object(pvp_scoreboard, "refresh_player", side_effect=(baseline, baseline)):
            pvp_ctf.execute(self.world, ["return"])
        self.assertEqual(self.emitted[-1][1]["status"], "score_unconfirmed")

    def test_ctf_deliver_from_inside_checks_own_flag_before_the_normal_trigger(self):
        from wowcli.gameplay.area_triggers import AreaTrigger

        self.world.map_id = 489
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        self.match.flag_positions = {1545: 1}
        holding = {1: {0: (0, {"spell_id": 23333})}}
        self.world.client_catalog = SimpleNamespace(area_triggers=lambda: [
            AreaTrigger(3646, 489, self.world.pos, 0, 5, (0, 0, 0), 0),
        ])
        self.world.play = SimpleNamespace(is_dead=lambda: False, vehicle=False,
                                          flight=SimpleNamespace(airborne=False),
                                          combat=SimpleNamespace(auras=holding), walk_to=lambda *a, **kw: "ok",
                                          _wait=lambda check, _: check())
        baseline = {"guid": "1", "team": "alliance", "objectives": {"flag_captures": 0}}
        credited = dict(baseline, objectives={"flag_captures": 1})

        def enter(id_, entered):
            self.assertEqual((id_, entered), (3646, 1))
            holding.clear()

        self.world.areatrigger = enter
        with patch.object(pvp_scoreboard, "refresh_player", side_effect=(baseline, baseline, credited)):
            pvp_ctf.execute(self.world, ["deliver"])
            self.assertEqual(self.emitted[-1][1]["status"], "own_flag_away")
            self.match.flag_positions[1545] = 0
            pvp_ctf.execute(self.world, ["deliver"])
        self.assertEqual(self.emitted[-1], ("pvp_ctf_result", {
            "status": "captured", "action": "deliver", "flag_owner": "horde", "team": "alliance",
            "destination": "alliance", "flag_captures": 1, "map_id": 489,
        }))

    def test_deepwind_cart_delivery_uses_the_depot_even_while_own_cart_is_carried(self):
        from wowcli.gameplay.area_triggers import AreaTrigger

        self.world.map_id = pvp_deepwind.MAP_ID
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        self.match.deepwind_carried = {"alliance_cart": True, "horde_cart": True}
        holding = {1: {0: (0, {"spell_id": 141210})}}
        start = self.world.pos
        depot = (start[0] + 10, start[1], start[2])
        self.world.client_catalog = SimpleNamespace(area_triggers=lambda: [
            AreaTrigger(9012, 1105, depot, 0, 5, (0, 0, 0), 0),
        ])

        def walk_to(destination, _range, command, _args, *, abort_fn, **_options):
            self.assertEqual((destination(), command), (depot, "pvp-cart"))
            self.assertFalse(abort_fn())
            self.world.pos = depot
            holding.clear()
            return "ok"

        self.world.play = SimpleNamespace(
            is_dead=lambda: False, vehicle=False, flight=SimpleNamespace(airborne=False),
            combat=SimpleNamespace(auras=holding), walk_to=walk_to, _wait=lambda check, _: check(),
        )
        self.world.areatrigger = Mock()
        baseline = {"guid": "1", "team": "alliance", "objectives": {"carts_captured": 0}}
        credited = dict(baseline, objectives={"carts_captured": 1})
        with patch.object(pvp_scoreboard, "refresh_player", side_effect=(baseline, credited)):
            pvp_ctf.execute(self.world, ["deliver"], cart=True)

        self.world.areatrigger.assert_not_called()
        self.assertEqual(self.emitted[-1], ("pvp_deepwind_cart_result", {
            "status": "captured", "action": "deliver", "cart_owner": "horde", "team": "alliance",
            "destination": "alliance", "carts_captured": 1, "map_id": 1105,
        }))

    def test_eye_capture_bar_is_tied_to_the_point_where_the_update_arrived(self):
        self.world.map_id = pvp_eye.MAP_ID
        self.world.pos = pvp_eye.POINT_POSITIONS["mage_tower"]
        self.match.observe_world_state(self.world, 2719, 67)
        self.match.observe_world_state(self.world, 2718, 1)
        points = self.match.snapshot(self.world)["capture_points"]
        self.assertEqual((points[0]["point"], points[0]["progress"]), ("mage_tower", 67))
        self.world.pos = pvp_eye.POINT_POSITIONS["draenei_ruins"]
        self.assertTrue(all(point["progress"] is None for point in self.match.snapshot(self.world)["capture_points"]))
        self.match.observe_world_state(self.world, 2719, 67)
        points = self.match.snapshot(self.world)["capture_points"]
        self.assertEqual((points[0]["point"], points[0]["progress"]), ("draenei_ruins", 67))

    def test_eye_capture_moves_into_the_area_and_waits_for_team_control(self):
        self.world.map_id = pvp_eye.MAP_ID
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        self.match.objective_icons = {"mage_tower": "neutral"}
        self.match.scoreboard = {"finished": False, "players": [
            {"guid": "1", "team": "alliance", "objectives": {"flag_captures": 0}},
        ]}

        def walk_to(target, stop_range, verb, args, **options):
            self.assertEqual((target(), verb, args), (pvp_eye.POINT_POSITIONS["mage_tower"],
                                                     "pvp-capture", ["mage_tower"]))
            self.assertLess(stop_range, pvp_eye.CAPTURE_RADIUS)
            self.assertTrue(options["require_path"])
            self.world.pos = target()
            self.match.observe_world_state(self.world, 2719, 69)
            self.match.observe_world_state(self.world, 2718, 1)
            return "ok"

        def wait(check, _timeout):
            if not check():
                self.match.observe_world_state(self.world, 2719, 70)
                self.match.observe_world_state(self.world, 2730, 1)
            return check()

        self.world.play = SimpleNamespace(objs={}, walk_to=walk_to, _wait=wait, is_dead=lambda: False,
                                          vehicle=False, flight=SimpleNamespace(airborne=False))
        with patch.object(self.match, "refresh_scoreboard", return_value=True):
            pvp_capture.execute(self.world, ["mage-tower"])
        self.assertEqual(self.emitted[-1], ("pvp_capture_result", {
            "status": "captured", "team": "alliance", "state": "alliance_controlled",
            "previous_state": "neutral", "progress": 70, "point": "mage_tower", "map_id": 566,
        }))

    def test_eye_capture_script_budget_covers_the_full_default_timeout(self):
        args = SimpleNamespace(hold=0, max_session=0)
        self.assertEqual(_session_budget(args, ["pvp-capture mage-tower"]), 274)
        self.assertEqual(_session_budget(args, ["pvp-capture blacksmith"]), 119)
        self.assertEqual(_session_budget(args, ["pvp-capture mage-tower timeout=240"]), 304)

    def test_eye_of_the_storm_flag_updates_drop_capture_and_respawn(self):
        self.world.map_id = 566
        for field, value in ((2757, 1), (2769, 2), (2757, 0), (2770, 1),
                             (2769, 1), (2770, 2)):
            self.match.observe_world_state(self.world, field, value)
        self.match.receive_sound(self.world, ByteReader(struct.pack("<BIB", 1, 8213, 0xA3)))
        self.assertEqual(self.match.snapshot(self.world)["objectives"]["netherstorm_flag"], "horde_carried")
        self.match.receive_sound(self.world, ByteReader(struct.pack("<BI", 0, 8213)))
        self.assertEqual(self.emitted[-1][1]["team"], "horde")
        self.match.observe_world_state(self.world, 2757, 1)
        self.assertEqual([data["value"] for event, data in self.emitted if event == "pvp_objective"], [
            "at_center", "alliance_carried", "dropped", "horde_carried", "respawning", "at_center",
        ])
        self.assertEqual(self.match.snapshot(self.world)["world_states"][2770], 2)

    def test_eye_of_the_storm_deduplicates_the_neutral_flag_and_clears_it_on_delivery(self):
        self.world.map_id = 566
        self.match.observe_world_state(self.world, 2757, 0)
        marker = struct.pack("<BBfBfB", 0x35, 1, 74.5, 0x13, 165.25, 3)
        packet = bytes.fromhex("00002a0a00") + marker * 2
        self.match.receive_carrier_positions(self.world, ByteReader(packet))
        status = self.match.snapshot(self.world)
        self.assertEqual(status["objectives"]["netherstorm_flag"], "alliance_carried")
        self.assertEqual(status["flag_carriers"], [
            {"guid": str(0x1234), "team": "alliance", "position": [165.25, 74.5], "flag_owner": "neutral"},
        ])
        self.match.receive_sound(self.world, ByteReader(struct.pack("<BI", 0, 8173)))
        self.match.receive_carrier_positions(self.world, ByteReader(packet))
        status = self.match.snapshot(self.world)
        self.assertEqual(status["objectives"]["netherstorm_flag"], "respawning")
        self.assertEqual(status["flag_carriers"], [])

    def test_eye_of_the_storm_initial_carrier_slots_are_defaults(self):
        self.world.map_id = 566
        states = ((0, 2757), (1, 2769), (1, 2770))
        header = struct.pack("<III", 566, 0, 0) + (len(states) << 3).to_bytes(3, "big")
        snapshot = header + b"".join(struct.pack("<iI", *pair) for pair in states)
        self.match.receive_initial(self.world, ByteReader(snapshot))
        self.assertEqual(self.emitted[-1][1]["objectives"]["netherstorm_flag"], "away_from_center")
        self.match.observe_world_state(self.world, 2769, 2)
        self.match.receive_initial(self.world, ByteReader(snapshot))
        self.assertEqual(self.emitted[-1][1]["objectives"]["netherstorm_flag"], "alliance_carried")

    def test_temple_positions_follow_held_orb_order_and_clear_released_holder(self):
        self.world.map_id = 998
        for field, value in ((6714, 0), (6715, 1), (6716, 0), (6717, 1), (6303, 5), (6304, 3)):
            self.match.observe_world_state(self.world, field, value)

        self.match.receive_carrier_positions(self.world, ByteReader(TOK_TWO_CARRIERS))
        initial = self.match.snapshot(self.world)
        self.assertEqual(initial["objectives"], {
            "blue_orb": "held", "purple_orb": "available", "green_orb": "held", "orange_orb": "available",
            "alliance_resources": 5, "horde_resources": 3,
        })
        self.assertEqual(initial["orb_carriers"], [
            {"guid": "4660", "team": "alliance", "position": [165.25, 74.5], "orb": "blue_orb"},
            {"guid": "22136", "team": "horde", "position": [145.0, -30.25], "orb": "green_orb"},
        ])
        self.match.observe_world_state(self.world, 6714, 1)
        self.assertEqual(self.match.snapshot(self.world)["orb_carriers"], initial["orb_carriers"][1:])

    def test_temple_leaves_marker_color_unknown_when_orb_count_differs(self):
        self.world.map_id = 998
        for field, value in ((6714, 0), (6715, 1), (6716, 1), (6717, 1)):
            self.match.observe_world_state(self.world, field, value)
        self.match.receive_carrier_positions(self.world, ByteReader(TOK_TWO_CARRIERS))
        carriers = self.match.snapshot(self.world)["orb_carriers"]
        self.assertEqual([row["orb"] for row in carriers], [None, None])
        self.assertEqual([row["team"] for row in carriers], ["alliance", "horde"])
        self.match.receive_carrier_positions(self.world, ByteReader(b"\x00\x00\x00"))
        self.assertEqual(self.match.snapshot(self.world)["orb_carriers"], [])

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

    def test_silvershard_cart_snapshot_uses_visible_units_and_control_auras(self):
        self.world.map_id = 727
        cart = SimpleNamespace(guid=1004, kind="unit", entry=60379, position=lambda: (8, 12, 2))
        second = SimpleNamespace(guid=1007, kind="unit", entry=60378, position=lambda: (17, 4, 2))
        other = SimpleNamespace(guid=1009, kind="unit", entry=60381, position=lambda: (4, 8, 2))
        auras = {1004: [{"spell_id": 116086}], 1007: []}
        combat = SimpleNamespace(snapshot=lambda guid: {"auras": auras.get(guid, [])})
        self.world.play = SimpleNamespace(objs={1004: cart, 1009: other, 1007: second}, combat=combat)
        for field, value in ((6437, 31), (6438, 17), (6875, 1), (6876, 79)):
            self.match.observe_world_state(self.world, field, value)
        snapshot = self.match.snapshot(self.world)
        self.assertEqual(snapshot["objectives"], {
            "alliance_resources": 31, "horde_resources": 17, "cart_control_visible": 1,
            "cart_control_progress": 79,
        })
        self.assertEqual(snapshot["mine_carts"], [
            {"cart": 1, "entry": 60378, "guid": "1007", "position": [17, 4, 2], "owner": None},
            {"cart": 2, "entry": 60379, "guid": "1004", "position": [8, 12, 2], "owner": "alliance"},
        ])
        auras[1004] = [{"spell_id": 116085}]
        del self.world.play.objs[1007]
        remaining, = self.match.snapshot(self.world)["mine_carts"]
        self.assertEqual(remaining["owner"], "horde")

    def test_silvershard_delivery_sound_reports_the_team(self):
        self.world.map_id = 727
        self.match.receive_sound(self.world, ByteReader(struct.pack("<BI", 0, 8213)))
        self.assertEqual(self.emitted[-1], ("pvp_mine_cart_delivery", {"map_id": 727, "team": "horde"}))
        self.match.receive_sound(self.world, ByteReader(struct.pack("<BI", 0, 8174)))
        self.assertEqual(len(self.emitted), 1)

    def test_deepwind_shared_icon_value_identifies_faction(self):
        self.world.map_id = 1105
        self.world.play = SimpleNamespace(objs={})
        states = ((2, 7856), (1, 7939), (1, 7861), (1, 8230), (31, 7880))
        header = struct.pack("<III", 1105, 0, 0) + (len(states) << 3).to_bytes(3, "big")
        initial = header + b"".join(struct.pack("<iI", *pair) for pair in states)
        self.match.receive_initial(self.world, ByteReader(initial))
        self.assertEqual(self.match.snapshot(self.world)["objectives"], {
            "goblin_mine": "alliance_controlled", "central_mine": "neutral",
            "pandaren_mine": "horde_contested", "alliance_bases": 1, "alliance_resources": 31,
        })
        self.match.observe_world_state(self.world, 7856, 0)
        self.assertEqual(self.match.snapshot(self.world)["objectives"]["goblin_mine"], "alliance_controlled")
        self.match.observe_world_state(self.world, 7856, 1)
        self.assertEqual(self.emitted[-1][1]["value"], "horde_controlled")

    def test_deepwind_cart_fields_use_owner_on_entry_and_thief_during_updates(self):
        self.world.map_id = 1105
        ground = SimpleNamespace(entry=220174, kind="go", guid=77, position=lambda: (2, 3, 4))
        self.world.play = SimpleNamespace(objs={77: ground})
        initial = struct.pack("<III", 1105, 0, 0) + b"\x00\x00\x10" + struct.pack("<iIiI", 2, 7904, 1, 7887)
        self.match.receive_initial(self.world, ByteReader(initial))
        objectives = self.match.snapshot(self.world)["objectives"]
        self.assertEqual(objectives, {"alliance_cart_carried": True, "horde_cart_carried": False})
        self.match.observe_world_state(self.world, 7904, 2)
        self.match.receive_carrier_positions(self.world, ByteReader(TOK_TWO_CARRIERS))
        carts = self.match.snapshot(self.world)["cart_carriers"]
        self.assertEqual([(row["team"], row["cart"]) for row in carts],
                         [("alliance", "horde_cart"), ("horde", "alliance_cart")])
        self.match.observe_world_state(self.world, 7904, 1)
        self.match.receive_carrier_positions(self.world, ByteReader(TOK_TWO_CARRIERS))
        status = self.match.snapshot(self.world)
        self.assertEqual(status["cart_carriers"], carts[1:])
        self.assertFalse(status["objectives"]["horde_cart_carried"])
        self.assertEqual(status["cart_objects"], [
            {"cart": "horde_cart", "status": "dropped", "guid": "77", "position": [2, 3, 4]},
        ])
        self.match.receive_carrier_positions(self.world, ByteReader(b"\x00\x00"))
        self.assertEqual(self.match.snapshot(self.world)["cart_carriers"], [])
        with self.assertRaisesRegex(ValueError, "invalid short"):
            self.match.receive_carrier_positions(self.world, ByteReader(b"\x00\x01"))

    def test_conquest_reports_reinforcements_capture_points_and_gate_breaches(self):
        self.world.map_id = 628
        states = ((300, 4226), (300, 4227), (1, 4294), (1, 4339), (1, 4345), (1, 4319), (1, 4318))
        header = struct.pack("<III", 628, 0, 0) + (len(states) << 3).to_bytes(3, "big")
        self.match.receive_initial(self.world, ByteReader(header + b"".join(
            struct.pack("<iI", *pair) for pair in states
        )))
        self.assertEqual(self.match.snapshot(self.world)["objectives"], {
            "alliance_reinforcements": 300, "horde_reinforcements": 300,
            "workshop": "neutral", "alliance_keep": "alliance_controlled", "horde_keep": "horde_controlled",
            "horde_west_gate": "unbreached", "horde_east_gate": "unbreached",
        })
        for field, value in ((4294, 0), (4228, 1), (4228, 0), (4229, 1), (4226, 301)):
            self.match.observe_world_state(self.world, field, value)
        self.match.observe_world_state(self.world, 4319, 0)
        self.assertEqual(self.match.snapshot(self.world)["objectives"]["horde_west_gate"], "unbreached")
        self.match.observe_world_state(self.world, 4320, 1)
        objectives = self.match.snapshot(self.world)["objectives"]
        self.assertEqual(objectives["workshop"], "alliance_controlled")
        self.assertEqual(objectives["alliance_reinforcements"], 301)
        self.assertEqual(objectives["horde_west_gate"], "breached")
        self.assertEqual(objectives["horde_east_gate"], "unbreached")
        self.assertEqual(self.emitted[-1], ("pvp_objective", {
            "map_id": 628, "field_id": 4320, "objective": "horde_west_gate", "value": "breached",
        }))

    def test_gunship_board_requires_teleport_to_the_factions_expected_carrier(self):
        from wowcli.gameplay import pvp_gunship

        self.world.map_id = 628
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.transport_guid = None
        self.world.transport_local = None
        self.world.pvp_match = self.match
        ally_guid, enemy_guid = (0x1FC << 52) + 1, (0x1FC << 52) + 2
        portal = SimpleNamespace(kind="go", guid=18, entry=195320, position=lambda: self.world.pos)
        ships = {
            ally_guid: SimpleNamespace(kind="go", entry=195121, position=lambda: None),
            enemy_guid: SimpleNamespace(kind="go", entry=195276, position=lambda: None),
        }
        play = SimpleNamespace(
            is_dead=lambda: False, vehicle=False, flight=SimpleNamespace(airborne=False),
            objs={18: portal, **ships}, teleport_arrival=None, _wait=lambda check, _: check(),
        )
        self.world.play = play
        self.match.objective_icons["hangar"] = "alliance_controlled"
        score = {"team": "alliance"}

        def land_on(guid):
            def use(portal_guid):
                self.assertEqual(portal_guid, 18)
                play.teleport_arrival = {"map_id": 628, "position": (100, 200, 300),
                                         "kind": "same_map", "transport_guid": guid}
            return use

        with patch.object(pvp_scoreboard, "refresh_player", return_value=score):
            self.world.gameobject_use = land_on(enemy_guid)
            pvp_gunship.execute(self.world, ["board"])
            self.assertEqual(self.emitted[-1][1]["status"], "boarding_unconfirmed")
            self.assertFalse(self.world.on_transport)
            self.world.gameobject_use = land_on(ally_guid)
            pvp_gunship.execute(self.world, ["board"])
            self.assertEqual(self.emitted[-1][1]["status"], "boarded")
            self.assertEqual(self.world.transport_guid, ally_guid)
            self.assertEqual(self.world.transport_local[:3], (11.69965, 0.034146, 20.53742))
            pvp_gunship.execute(self.world, ["board"])
            self.assertEqual(self.emitted[-1][1]["status"], "already_aboard")

    def test_conquest_plant_uses_requested_inventory_bomb_and_confirms_enemy_gate(self):
        from wowcli.gameplay import item_use, pvp_conquest_siege

        self.world.map_id = 628
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        gate = SimpleNamespace(kind="go", entry=195496, guid=18, position=lambda: (11, 20, 30),
                               u32=lambda idx, default: 255 << 24)
        self.world.play = SimpleNamespace(
            is_dead=lambda: False, vehicle=False, flight=SimpleNamespace(airborne=False),
            objs={18: gate}, face=Mock(), _wait=lambda check, _: check(),
            item_count=lambda entry: 1, inventory=lambda: [(255, 23, 88, 46847, 1), (255, 24, 89, 47030, 1)],
        )
        self.match.objective_icons = {"horde_west_gate": "unbreached"}
        baseline = {"team": "alliance", "objectives": {}}

        def breach(world, bag, slot, guid, entry, *, timeout, dest):
            self.assertEqual((world, bag, slot, guid, entry),
                             (self.world, 255, 23, 88, 46847))
            self.assertEqual(tuple(dest), gate.position())
            self.match.objective_icons["horde_west_gate"] = "breached"
            gate.u32 = lambda idx, default: 0
            return {"status": "executed", "consumed": 1, "item_id": entry}

        with patch.object(pvp_scoreboard, "refresh_player", return_value=baseline), \
                patch.object(item_use, "confirm", side_effect=breach) as use:
            pvp_conquest_siege.execute(self.world, ["plant", "alliance-west-gate", "workshop"])
            self.assertEqual(self.emitted[-1][1]["status"], "friendly_gate")
            use.assert_not_called()
            pvp_conquest_siege.execute(self.world, ["plant", "horde-west-gate", "workshop"])
        kind, result = self.emitted[-1]
        self.assertEqual(kind, "pvp_seaforium_result")
        self.assertEqual((result["status"], result["unlocked_keep"]), ("breached", "horde_keep"))
        self.assertEqual((result["previous_gate_health_pct"], result["gate_health_pct"]), (100.0, 0.0))

    def test_strand_capture_observes_gate_unlock_and_confirms_flag_and_cast(self):
        self.world.map_id = 607
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        flag = SimpleNamespace(guid=11, kind="go", entry=191309, position=lambda: self.world.pos)
        self.world.play = SimpleNamespace(objs={11: flag}, is_dead=lambda: False, vehicle=False,
                                          flight=SimpleNamespace(airborne=False),
                                          walk_to=lambda *_, **__: "ok", _wait=lambda check, _: check())
        self.match.objective_icons = {"attacking_team": "alliance", "central_graveyard": "horde",
                                      "green_gate": "destroyed", "purple_gate": "damaged"}
        self.match.scoreboard = {"finished": False, "players": [{"guid": "1", "team": "alliance"}]}

        def opening(_world, spell, guid, _timeout):
            self.assertEqual((spell, guid), (21651, 11))
            self.match.objective_icons["central_graveyard"] = "alliance"
            return {"status": "executed"}

        self.world.casts = SimpleNamespace(run=opening)
        with patch.object(self.match, "refresh_scoreboard", return_value=True):
            self.assertTrue(self.match.snapshot(self.world)["capture_banners"][0]["locked"])
            pvp_capture.execute(self.world, ["central-graveyard"])
            self.assertEqual(self.emitted[-1][1]["status"], "banner_locked")
            self.match.objective_icons["purple_gate"] = "destroyed"
            self.assertFalse(self.match.snapshot(self.world)["capture_banners"][0]["locked"])
            pvp_capture.execute(self.world, ["central-graveyard"])
            self.assertEqual(self.emitted[-1], ("pvp_capture_result", {
                "status": "captured", "point": "central_graveyard", "team": "alliance", "map_id": 607,
                "previous_state": "horde", "state": "alliance", "banner_guid": "11",
            }))
            self.assertEqual(self.match.snapshot(self.world)["capture_banners"], [])
            self.match.objective_icons["attacking_team"] = "horde"
            pvp_capture.execute(self.world, ["central-graveyard"])
            self.assertEqual(self.emitted[-1][1]["status"], "not_attacking_team")

    def test_strand_plant_requires_personal_credit_to_confirm_destroyed_gate(self):
        from wowcli.gameplay import pvp_seaforium, pvp_strand

        self.world.map_id = pvp_strand.MAP_ID
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        gate = SimpleNamespace(kind="go", entry=190722, guid=18, position=lambda: (11, 20, 30),
                               u32=lambda idx, default: default)
        auras = {1: {0: (0, {"spell_id": pvp_seaforium.CARRY_AURA})}}
        self.world.play = SimpleNamespace(
            is_dead=lambda: False, vehicle=False, flight=SimpleNamespace(airborne=False),
            combat=SimpleNamespace(auras=auras), objs={18: gate}, face=Mock(),
            _wait=lambda check, _: check(),
        )
        self.match.world_states[pvp_strand.TIMER_VISIBLE_FIELD] = 1
        self.match.objective_icons["attacking_team"] = "alliance"
        baseline = {"team": "alliance", "objectives": {"gates_destroyed": 0}}

        def blast(spell, *, dest):
            self.assertEqual((spell, tuple(dest)), (pvp_seaforium.PLANT_SPELL, gate.position()))
            self.match.objective_icons["green_gate"] = "destroyed"

        self.world.cast = blast
        for credit, expected in ((0, "destruction_unconfirmed"), (1, "destroyed")):
            with self.subTest(credit=credit):
                self.match.objective_icons["green_gate"] = "intact"
                after = dict(baseline, objectives={"gates_destroyed": credit})
                with patch.object(pvp_scoreboard, "refresh_player", side_effect=(baseline, after)):
                    pvp_seaforium.execute(self.world, ["plant", "green-gate"])
                kind, result = self.emitted[-1]
                self.assertEqual(kind, "pvp_seaforium_result")
                self.assertEqual((result["status"], result["gate_state"]), (expected, "destroyed"))
                self.assertEqual(result.get("gates_destroyed"), credit or None)

        def chip_gate(spell, *, dest):
            self.assertEqual(spell, pvp_seaforium.PLANT_SPELL)
            gate.u32 = lambda idx, default: 31 << 24
            auras.clear()

        gate.u32 = lambda idx, default: 77 << 24
        self.match.objective_icons["green_gate"] = "damaged"
        self.world.cast = chip_gate
        with patch.object(pvp_scoreboard, "refresh_player", return_value=baseline):
            pvp_seaforium.execute(self.world, ["plant", "green_gate"])
        self.assertEqual(self.emitted[-1][1]["status"], "damaged")
        self.assertEqual(self.emitted[-1][1]["previous_gate_health_pct"], 30.2)
        self.assertEqual(self.emitted[-1][1]["gate_health_pct"], 12.2)

    def test_visible_gates_keep_health_separate_from_the_world_state(self):
        for map_id, entry, name, state in ((607, 190722, "green_gate", "intact"),
                                          (628, 195496, "horde_west_gate", "unbreached")):
            with self.subTest(map_id=map_id):
                self.world.map_id = map_id
                self.match.objective_icons = {name: state}
                gate = SimpleNamespace(kind="go", guid=17, entry=entry, position=lambda: (13, 24, 30),
                                       u32=Mock(return_value=(231 << 24) | 0xFFFFFF))
                self.world.play = SimpleNamespace(objs={17: gate})
                data = self.match.snapshot(self.world)
                row, = data["visible_gates"]
                self.assertEqual((row["gate"], row["guid"], row["state"]), (name, "17", state))
                self.assertEqual((row["health_byte"], row["health_pct"], row["distance"]), (231, 90.6, 5))
                gate.u32.assert_called_once_with(0x012, None)
                gate.u32.return_value = 0
                self.assertEqual(self.match.snapshot(self.world)["visible_gates"][0]["health_pct"], 0)
                gate.u32.return_value = None
                self.assertIsNone(self.match.snapshot(self.world)["visible_gates"][0]["health_pct"])
                self.world.play.objs.clear()
                off_screen = self.match.snapshot(self.world)
                self.assertEqual(off_screen["visible_gates"], [])
                self.assertEqual(off_screen["objectives"][name], state)

    def test_strand_siege_side_switch_and_clickable_vehicles(self):
        self.world.map_id = 607
        self.world.play.objs = {
            guid: SimpleNamespace(guid=guid, entry=entry, kind="unit", health=800, max_health=900,
                                  position=lambda: (11, 21, 31), alive=lambda: True,
                                  npc_flags=flags, unit_flags=0)
            for guid, entry, flags in ((8, 28781, 0x01000000), (9, 27894, 0))
        }
        self.match.objective_icons["attacking_team"] = "alliance"
        first = self.match.snapshot(self.world)["siege_vehicles"]
        self.assertEqual([(row["type"], row["team"], row["clickable"]) for row in first],
                         [("demolisher", "alliance", True), ("cannon", "horde", False)])
        self.match.objective_icons["attacking_team"] = "horde"
        second = self.match.snapshot(self.world)["siege_vehicles"]
        self.assertEqual([row["team"] for row in second], ["horde", "alliance"])

    def test_strand_relic_distinguishes_early_capture_from_natural_round_timeout(self):
        from wowcli.gameplay import pvp_strand, pvp_strand_relic

        self.world.map_id = pvp_strand.MAP_ID
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        relic = SimpleNamespace(kind="go", entry=192834, guid=18, position=lambda: self.world.pos)
        self.world.play = SimpleNamespace(
            is_dead=lambda: False, vehicle=False, flight=SimpleNamespace(airborne=False),
            objs={18: relic}, _wait=lambda check, _: check(),
        )
        baseline = {"guid": "1", "team": "alliance"}

        def resolve_after_use(guid):
            self.assertEqual(guid, 18)
            self.match.objective_icons["attacking_team"] = "horde"

        self.world.gameobject_use = resolve_after_use
        for round_end, expected in ((200, "captured"), (99, "capture_unconfirmed")):
            with self.subTest(round_end=round_end):
                self.match.objective_icons = {"attacking_team": "alliance", "ancient_gate": "destroyed"}
                self.match.world_states = {pvp_strand.TIMER_VISIBLE_FIELD: 1, pvp_strand.ROUND_END_FIELD: round_end}
                with patch.object(pvp_scoreboard, "refresh_player", return_value=baseline), \
                        patch.object(pvp_strand_relic.time, "time", return_value=100):
                    pvp_strand_relic.execute(self.world, [])
                self.assertEqual(self.emitted[-1], ("pvp_relic_result", {
                    "status": expected, "team": "alliance", "relic_guid": "18",
                    "outcome": "sides_swapped", "next_attacker": "horde", "map_id": 607,
                }))

    def test_strand_tracks_gate_damage_graveyard_and_attackers_across_rounds(self):
        self.world.map_id = 607
        states = ((1, 4352), (0, 4353), (1, 3623), (1, 3849), (1, 3633))
        header = struct.pack("<III", 607, 0, 0) + (len(states) << 3).to_bytes(3, "big")
        self.match.receive_initial(self.world, ByteReader(header + b"".join(
            struct.pack("<iI", *pair) for pair in states
        )))
        self.assertEqual(self.match.snapshot(self.world)["objectives"], {
            "attacking_team": "alliance", "defending_team": "horde",
            "green_gate": "intact", "ancient_gate": "intact",
            "left_graveyard": "horde", "round_timer_visible": 0,
        })
        for field, value in ((3564, 1), (3557, 1600), (3623, 2)):
            self.match.observe_world_state(self.world, field, value)
        with patch("wowcli.gameplay.pvp_strand.time.time", return_value=1012):
            result = self.match.snapshot(self.world)["objectives"]
        self.assertEqual(result["round_seconds_remaining"], 588)
        self.assertEqual(result["green_gate"], "damaged")

        for field, value in ((3623, 3), (3635, 1), (3633, 0)):
            self.match.observe_world_state(self.world, field, value)
        result = self.match.snapshot(self.world)["objectives"]
        self.assertEqual(result["green_gate"], "destroyed")
        self.assertEqual(result["left_graveyard"], "alliance")

        for field, value in ((3564, 0), (4353, 1), (4352, 0), (3623, 1)):
            self.match.observe_world_state(self.world, field, value)
        self.assertEqual(self.match.snapshot(self.world)["objectives"], {
            "attacking_team": "horde", "defending_team": "alliance",
            "green_gate": "intact", "ancient_gate": "intact",
            "left_graveyard": "alliance", "round_timer_visible": 0,
        })

    def test_alterac_resolves_shared_banners_by_position_and_ownership(self):
        self.world.map_id = pvp_alterac.MAP_ID
        positions = pvp_alterac.BANNER_POSITIONS
        self.world.pos = positions["stormpike_aid_station"]
        objects = (
            (11, 178365, positions["stormpike_aid_station"]),
            (12, 178365, positions["stormpike_graveyard"]),
            (13, 179287, positions["stormpike_graveyard"]),
            (14, 178943, positions["iceblood_tower"]),
            (15, 178365, (100, 200, 300)),
            (16, 180418, positions["snowfall_graveyard"]),
        )
        self.world.play.objs = {
            guid: SimpleNamespace(guid=guid, kind="go", entry=entry, position=lambda pos=position: pos)
            for guid, entry, position in objects
        }
        for field in (1325, 1336, 1368, 1966):
            self.match.observe_world_state(self.world, field, 1)
        banners = self.match.snapshot(self.world)["capture_banners"]
        self.assertEqual([(b["point"], b["guid"], b["state"]) for b in banners], [
            ("stormpike_aid_station", "11", "alliance_controlled"),
            ("stormpike_graveyard", "13", "horde_contested"),
            ("snowfall_graveyard", "16", "neutral"),
        ])

    def test_alterac_commander_state_requires_a_visible_unit(self):
        self.world.map_id = pvp_alterac.MAP_ID
        self.world.pos = (-542.23, -165.35, 57.7886)
        captain = SimpleNamespace(guid=17, kind="unit", entry=11947, health=0, max_health=0,
                                  position=lambda: (-545.23, -165.35, 57.7886))
        captain.alive = lambda: captain.health > 0
        self.world.play.objs[captain.guid] = captain

        def commanders():
            return {row["name"]: row for row in self.match.snapshot(self.world)["alterac_commanders"]}

        self.assertEqual({row["state"] for row in commanders().values()}, {"unobserved"})
        captain.health, captain.max_health = 850, 1000
        observed = commanders()["captain_galvangar"]
        self.assertEqual((observed["state"], observed["distance"], observed["health"]), ("alive", 3.0, 850))
        captain.health = 0
        dead = commanders()["captain_galvangar"]
        self.assertEqual((dead["state"], dead["guid"]), ("dead", "17"))
        del self.world.play.objs[captain.guid]
        self.assertEqual(commanders()["captain_galvangar"]["state"], "unobserved")
        self.world.map_id = 0
        self.assertNotIn("alterac_commanders", self.match.snapshot(self.world))

    def test_alterac_tower_defense_requires_tower_credit(self):
        self.world.map_id = pvp_alterac.MAP_ID
        self.world.pos = pvp_alterac.BANNER_POSITIONS["stoneheart_bunker"]
        self.world.char_guid = 1
        self.world.on_transport = False
        self.world.pvp_match = self.match
        flag = SimpleNamespace(guid=12, kind="go", entry=179435, position=lambda: self.world.pos)
        self.world.play = SimpleNamespace(objs={12: flag}, is_dead=lambda: False, vehicle=False,
                                          flight=SimpleNamespace(airborne=False),
                                          walk_to=lambda *_, **__: "ok", _wait=lambda check, _: check())
        self.match.scoreboard = {"finished": False, "players": [
            {"guid": "1", "team": "alliance", "objectives": {}},
        ]}
        for credit, expected in (("graveyards_defended", "score_unconfirmed"), ("towers_defended", "defended")):
            with self.subTest(credit=credit):
                self.match.objective_icons = {"stoneheart_bunker": "horde_contested"}

                def opening(_world, spell, guid, _timeout):
                    self.assertEqual((spell, guid), (21651, 12))
                    self.match.observe_world_state(self.world, 1364, 1)
                    self.match.scoreboard["players"] = [
                        {"guid": "1", "team": "alliance", "objectives": {credit: 1}},
                    ]
                    return {"status": "executed"}

                self.world.casts = SimpleNamespace(run=opening)
                with patch.object(self.match, "refresh_scoreboard", return_value=True):
                    pvp_capture.execute(self.world, ["stoneheart-bunker"])
                self.assertEqual(self.emitted[-1], ("pvp_capture_result", {
                    "status": expected, "point": "stoneheart_bunker", "team": "alliance", "map_id": 30,
                    "previous_state": "horde_contested", "state": "alliance_controlled", "banner_guid": "12",
                }))

    def test_alterac_preserves_destroyed_towers_and_live_mine_ownership(self):
        self.world.map_id = 30
        # Irondeep's initial owner comes in a separate world-state update.
        self.match.observe_world_state(self.world, 1360, 1)
        states = ((600, 3127), (525, 3128), (1, 1966), (1, 1378), (1, 1368))
        header = struct.pack("<III", 30, 0, 0) + (len(states) << 3).to_bytes(3, "big")
        self.match.receive_initial(self.world, ByteReader(header + b"".join(
            struct.pack("<iI", *pair) for pair in states
        )))
        self.assertEqual(self.match.snapshot(self.world)["objectives"], {
            "alliance_reinforcements": 600, "horde_reinforcements": 525,
            "snowfall_graveyard": "neutral", "dun_baldar_south_bunker": "horde_contested",
            "iceblood_tower": "destroyed", "irondeep_mine": "neutral",
        })

        # Alterac sends the new icon before clearing the previous one.
        for field, value in ((1343, 1), (1966, 0), (1358, 1), (1360, 0), (1370, 1), (1378, 0), (3127, 526)):
            self.match.observe_world_state(self.world, field, value)
        objectives = self.match.snapshot(self.world)["objectives"]
        self.assertEqual(objectives["snowfall_graveyard"], "alliance_contested")
        self.assertEqual(objectives["irondeep_mine"], "alliance_controlled")
        self.assertEqual(objectives["dun_baldar_south_bunker"], "destroyed")
        self.assertEqual(objectives["alliance_reinforcements"], 526)

        anchor = pvp_alterac.MINES["irondeep_mine"][0]
        self.world.pos = anchor
        self.world.play.objs = {
            101: SimpleNamespace(guid=101, kind="unit", entry=11657,
                                 alive=lambda: True, position=lambda: anchor),
            102: SimpleNamespace(guid=102, kind="unit", entry=13078,
                                 alive=lambda: True, position=lambda: anchor),
        }
        mines = self.match.snapshot(self.world)["alterac_mines"]
        self.assertEqual([(mine["point"], mine["chief_entry"], mine["chief_guid"]) for mine in mines],
                         [("irondeep_mine", 13078, "102"), ("coldtooth_mine", None, None)])


class OutdoorBattlefieldTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.world = SimpleNamespace(
            map_id=732, events=[],
            emit=lambda event, data: self.events.append((event, json.loads(data))),
            send_packet=lambda *args: self.fail("outdoor status does not request a scoreboard"),
        )
        self.match = pvp.PvpMatch()

    def snapshot(self, zone, states):
        count = BitWriter()
        count.bits(len(states), 21)
        body = (struct.pack("<III", self.world.map_id, zone, 0) + count.flush()
                + b"".join(struct.pack("<iI", value, field) for field, value in states.items()))
        self.match.receive_initial(self.world, ByteReader(body))

    def _prepare_exit(self):
        self.world.send_packet = Mock()
        self.world.pos = (-1100, 1150, 120)
        self.world.on_transport = False
        self.world.play = SimpleNamespace(teleport_arrival=None, vehicle=False, pending_worldport=None,
                                          on_taxi=lambda: False, _wait=lambda done, seconds: done())

    def test_leaving_a_battlefield_needs_a_fresh_teleport_and_zone_change(self):
        self._prepare_exit()
        self.snapshot(5095, {5344: 0, 5332: 1200})
        self.match.leave_battlefield(self.world, [])
        self.assertEqual(self.events[-1][1]["command"], "battlefield-leave confirm=1")
        self.world.send_packet.assert_not_called()

        def updates(done, timeout):
            self.assertFalse(done())
            self.world.play.teleport_arrival = {"map_id": 732, "kind": "same_map"}
            self.assertFalse(done())
            self.world.pos = (-605.5, 1181.31, 95.96)
            self.snapshot(5389, {})
            return done()

        self.world.play._wait = updates
        self.match.leave_battlefield(self.world, ["confirm=1"])
        self.world.send_packet.assert_called_once_with(0x0343, b"")
        event, data = self.events[-1]
        self.assertEqual((event, data["status"], data["battlefield"]), ("battlefield_leave", "left", "tol_barad"))
        self.assertEqual((data["zone_id"], data["current_zone_id"]), (5095, 5389))
        self.match.leave_battlefield(self.world, ["confirm=1"])
        self.assertEqual(self.events[-1][1]["status"], "outside")
        self.world.send_packet.assert_called_once()

    def test_leaving_without_a_teleport_is_unconfirmed(self):
        self._prepare_exit()
        self.world.map_id = 571
        self.snapshot(4197, {3710: 1})
        self.world.play.teleport_arrival = {"map_id": 571, "kind": "same_map"}

        def walk_out(done, timeout):
            self.snapshot(210, {})
            return done()

        self.world.play._wait = walk_out
        self.match.leave_battlefield(self.world, ["confirm=1"])
        self.assertEqual(self.events[-1][1]["status"], "unconfirmed")
        self.assertEqual(self.events[-1][1]["battlefield"], "wintergrasp")

    def test_exit_is_local_outside_managed_zones_and_while_in_transit(self):
        self._prepare_exit()
        with self.assertRaises(ValueError):
            self.match.leave_battlefield(self.world, ["confirm=0"])
        self.snapshot(5095, {0x914: 0})
        self.match.leave_battlefield(self.world, ["confirm=1"])
        self.assertEqual(self.events[-1][1]["status"], "awaiting_world_states")
        self.snapshot(5095, {5344: 1})
        self.world.play.vehicle = True
        self.match.leave_battlefield(self.world, ["confirm=1"])
        self.assertEqual(self.events[-1][1]["status"], "in_transit")
        self.world.map_id = 529
        self.match.leave_battlefield(self.world, ["confirm=1"])
        self.assertEqual(self.events[-1][1]["status"], "outside")
        self.world.send_packet.assert_not_called()

    def test_outdoor_scope_survives_main_zone_generic_packet_and_clears_in_peninsula(self):
        self.snapshot(5095, {5344: 0, 5332: 1200, 5469: 1, 5422: 1})
        self.snapshot(5095, {0x914: 0})  # Generic initialization follows the native battlefield packet.
        with patch("wowcli.gameplay.pvp.time.time", return_value=1050):
            self.match.execute(self.world, ["refresh"])
        status = self.events[-1][1]
        self.assertEqual((status["mode"], status["refresh"]), ("outdoor_battlefield", "passive"))
        self.assertEqual(status["objectives"]["phase"], "peace")
        self.assertEqual(status["objectives"]["seconds_remaining"], 150)
        self.assertEqual(status["objectives"]["ironclad_garrison"], "alliance_controlled")
        self.snapshot(5389, {0x914: 0})
        self.match.observe_world_state(self.world, 5348, 3)
        status = self.match.snapshot(self.world)
        self.assertEqual(status["status"], "outside")
        self.assertEqual(status["objectives"], {})
        self.assertEqual(status["world_states"], {})

    def test_battle_snapshot_resets_icons_and_applies_live_capture_and_tower_updates(self):
        self.snapshot(5095, {5344: 0, 5684: 1, 5332: 1200, 5469: 1, 5431: 1})
        self.snapshot(5095, {5344: 1, 5333: 2000, 5469: 1, 5546: 1, 5420: 1, 5443: 1})
        objectives = self.match.snapshot(self.world)["objectives"]
        self.assertEqual((objectives["phase"], objectives["attacking_team"]), ("battle", "alliance"))
        self.assertIsNone(objectives["next_battle_at"])
        self.assertIsNone(objectives["slagworks"])
        self.match.observe_world_state(self.world, 5421, 1)
        self.assertEqual(self.events[-1][1]["value"], "alliance_capturing")
        self.match.observe_world_state(self.world, 5443, 0)
        self.match.observe_world_state(self.world, 5445, 1)
        self.match.observe_world_state(self.world, 5333, 2300)
        self.match.observe_world_state(self.world, 5376, 1)
        self.match.observe_world_state(self.world, 5377, 62)
        objectives = self.match.snapshot(self.world)["objectives"]
        self.assertEqual((objectives["east_spire"], objectives["battle_ends_at"]), ("destroyed", 2300))
        self.assertEqual(objectives["capture_bar_progress"], 62)
        self.match.observe_world_state(self.world, 5376, 0)
        self.assertNotIn("capture_bar_progress", self.match.snapshot(self.world)["objectives"])

    def test_wintergrasp_workshop_vehicle_and_building_updates(self):
        self.world.map_id = 571
        fields = {3710: 1, 3781: 1400, 3802: 1, 3803: 0, 3701: 7, 3705: 7, 3763: 4,
                  3490: 0, 3491: 8, 3680: 0, 3681: 16}
        self.snapshot(4197, fields)
        for field, value in ((3701, 4), (3491, 12), (3490, 1), (3705, 8), (3763, 6)):
            self.match.observe_world_state(self.world, field, value)
        with patch("wowcli.gameplay.pvp.time.time", return_value=1350):
            self.match.execute(self.world, ["refresh"])
        status = self.events[-1][1]
        self.assertEqual((status["battlefield"], status["refresh"]), ("wintergrasp", "passive"))
        self.assertEqual(status["objectives"], {
            "phase": "battle", "defending_team": "horde", "attacking_team": "alliance",
            "next_battle_at": None, "battle_ends_at": 1400, "seconds_remaining": 50,
            "horde_vehicles": 1, "horde_vehicle_limit": 12,
            "alliance_vehicles": 0, "alliance_vehicle_limit": 16,
            "sunken_ring_workshop": "horde", "south_tower": "alliance_damaged", "fortress_gate": "horde_destroyed",
        })
        changed = {row["objective"]: row["value"] for kind, row in self.events if kind == "pvp_objective"}
        self.assertEqual(changed["sunken_ring_workshop"], "horde")
        self.assertEqual(changed["fortress_gate"], "horde_destroyed")

        for field, value in ((3501, 1), (3502, 60), (3508, 15)):
            self.match.observe_world_state(self.world, field, value)
        objectives = self.match.snapshot(self.world)["objectives"]
        self.assertEqual(objectives["capture_bar_progress"], 60)
        self.assertEqual(objectives["capture_bar_neutral_percent"], 15)
        self.match.observe_world_state(self.world, 3501, 0)
        self.assertNotIn("capture_bar_progress", self.match.snapshot(self.world)["objectives"])

    def test_wintergrasp_waits_for_zone_data_and_clears_on_same_map_departure(self):
        self.world.map_id = 571
        self.snapshot(4197, {0x914: 0})
        self.match.observe_world_state(self.world, 3705, 7)
        self.assertEqual(self.match.snapshot(self.world)["status"], "awaiting_world_states")
        self.assertEqual(self.match.snapshot(self.world)["world_states"], {})
        self.snapshot(4197, {3710: 0, 3781: 2300, 3802: 0, 3803: 1})
        objectives = self.match.snapshot(self.world)["objectives"]
        self.assertEqual((objectives["phase"], objectives["defending_team"]), ("peace", "alliance"))
        self.assertIsNone(objectives["attacking_team"])
        self.assertEqual(objectives["next_battle_at"], 2300)
        self.snapshot(4395, {3710: 1, 3781: 1400})
        self.match.observe_world_state(self.world, 3491, 12)
        status = self.match.snapshot(self.world)
        self.assertEqual((status["status"], status["zone_id"]), ("outside", 4395))
        self.assertEqual((status["objectives"], status["world_states"]), ({}, {}))

    def test_hellfire_captures_follow_zone_and_clear_when_leaving(self):
        self.world.map_id = 530
        self.snapshot(3483, {2478: 0, 2476: 0, 2473: 0, 2485: 1, 2482: 1, 2472: 1, 2489: 1, 2490: 1})
        for field, value in ((2485, 0), (2483, 1), (2476, 1), (2473, 1), (2474, 68), (2475, 20)):
            self.match.observe_world_state(self.world, field, value)
        self.match.execute(self.world, ["refresh"])
        status = self.events[-1][1]
        self.assertEqual((status["battlefield"], status["refresh"]), ("hellfire_peninsula", "passive"))
        self.assertEqual(status["objectives"], {
            "alliance_towers": 1, "horde_towers": 0, "broken_hill": "alliance",
            "the_overlook": "neutral", "the_stadium": "neutral", "capture_bar_visible": 1,
            "capture_bar_progress": 68, "capture_bar_neutral_percent": 20,
        })
        changed = {row["objective"]: row["value"] for kind, row in self.events if kind == "pvp_objective"}
        self.assertEqual(changed["broken_hill"], "alliance")

        # The server clears Hellfire's overlay before it initializes the destination zone.
        before = len(self.events)
        for field in (2490, 2489, 2476, 2483):
            self.match.observe_world_state(self.world, field, 0)
        self.assertEqual(len(self.events), before)
        self.snapshot(3703, {2478: 9})
        self.match.observe_world_state(self.world, 2476, 2)
        status = self.match.snapshot(self.world)
        self.assertEqual((status["status"], status["zone_id"]), ("outside", 3703))
        self.assertEqual((status["objectives"], status["world_states"]), ({}, {}))

    def test_hellfire_waits_for_state_instead_of_reporting_fallback_icons(self):
        self.world.map_id = 530
        self.snapshot(3483, {2478: 0, 2476: 0, 2473: 0, 2484: 1, 2481: 1, 2470: 1, 2489: 1, 2490: 1})
        status = self.match.snapshot(self.world)
        self.assertEqual(status["status"], "awaiting_world_states")
        self.assertEqual(status["objectives"], {})
        self.assertEqual(self.events, [])

    def test_halaa_updates_guard_count_and_roosts_and_clears_on_zone_change(self):
        self.world.map_id = 530
        self.snapshot(3518, {2493: 15, 2491: 15, 2495: 0, 2673: 1, 2502: 1, 2760: 1, 2762: 1})
        for field, value in ((2491, 14), (2760, 0), (2668, 1), (2495, 1), (2494, 34), (2497, 15)):
            self.match.observe_world_state(self.world, field, value)
        self.match.execute(self.world, ["refresh"])
        status = self.events[-1][1]
        self.assertEqual((status["battlefield"], status["refresh"]), ("halaa", "passive"))
        self.assertEqual(status["objectives"], {
            "halaa": "alliance", "defending_team": "alliance", "guards_remaining": 14, "guard_limit": 15,
            "north_roost": "horde_destroyed", "south_roost": "horde_ready",
            "west_roost": None, "east_roost": None, "capture_bar_visible": 1,
            "capture_bar_progress": 34, "capture_bar_neutral_percent": 15,
        })
        event_count = len(self.events)
        for field in (2502, 2493, 2491, 2673):
            self.match.observe_world_state(self.world, field, 0)
        self.assertEqual(len(self.events), event_count)

        self.snapshot(3483, {2478: 0, 2476: 1, 2483: 1, 2482: 1, 2472: 1})
        self.match.observe_world_state(self.world, 2491, 12)
        status = self.match.snapshot(self.world)
        self.assertEqual(status["battlefield"], "hellfire_peninsula")
        self.assertEqual(status["objectives"]["broken_hill"], "alliance")
        self.assertNotIn("guards_remaining", status["objectives"])
        self.assertNotIn(2491, status["world_states"])

    def test_halaa_neutral_hides_the_default_guard_count(self):
        self.world.map_id = 530
        self.snapshot(3518, {2493: 15, 2491: 15, 2502: 0, 2503: 0, 2671: 1})
        objectives = self.match.snapshot(self.world)["objectives"]
        self.assertEqual(objectives["halaa"], "neutral")
        self.assertIsNone(objectives["guards_remaining"])
        self.assertEqual(objectives["guard_limit"], 15)

    def test_halaa_fallback_waits_for_a_nonzero_guard_limit(self):
        self.world.map_id = 530
        self.snapshot(3518, {2493: 0, 2491: 0, 2671: 0})
        self.assertEqual(self.match.snapshot(self.world)["status"], "awaiting_world_states")
        self.assertEqual(self.match.snapshot(self.world)["objectives"], {})
        self.assertEqual(self.events, [])

    def test_zangarmarsh_tracks_both_beacons_and_separates_scout_from_carried_flag(self):
        self.world.map_id = 530
        self.world.char_guid = 7
        combat = SimpleNamespace(auras={9: {0: (0, {"spell_id": 32431})}}, complete_auras={7})
        self.world.play = SimpleNamespace(combat=combat)
        self.snapshot(3521, {2653: 1, 2652: 1, 2646: 1, 2647: 1, 2656: 1, 2657: 1})
        for field, value in ((2652, 0), (2650, 1), (2646, 0), (2644, 1), (2655, 1),
                             (2656, 0), (2533, 1), (2534, 70), (2535, 20)):
            self.match.observe_world_state(self.world, field, value)
        self.match.execute(self.world, ["refresh"])
        status = self.events[-1][1]
        self.assertEqual((status["battlefield"], status["refresh"]), ("zangarmarsh", "passive"))
        self.assertEqual(status["objectives"], {
            "east_beacon": "alliance", "west_beacon": "alliance", "twin_spire_graveyard": "neutral",
            "east_beacon_capture_bar_visible": 1, "east_beacon_capture_progress": 70,
            "east_beacon_neutral_percent": 20, "alliance_scout_flag_ready": True, "horde_scout_flag_ready": False,
        })
        self.assertEqual(status["personal_standard"]["status"], "not_active")
        combat.auras[7] = {0: (0, {"spell_id": 32430})}
        carrier = self.match.snapshot(self.world)
        self.assertEqual(carrier["personal_standard"], {"status": "carrying", "faction": "alliance", "spell_id": 32430})
        self.match.observe_world_state(self.world, 2647, 0)
        self.match.observe_world_state(self.world, 2648, 1)
        combat.auras[7].clear()
        self.assertEqual(self.match.snapshot(self.world)["objectives"]["twin_spire_graveyard"], "alliance")
        self.assertEqual(self.match.snapshot(self.world)["personal_standard"]["status"], "not_active")

        self.snapshot(3518, {2493: 15, 2671: 1})
        status = self.match.snapshot(self.world)
        self.assertEqual(status["battlefield"], "halaa")
        self.assertNotIn("personal_standard", status)
        self.assertNotIn("east_beacon", status["objectives"])

    def test_zangarmarsh_waits_on_the_default_world_state_packet(self):
        self.world.map_id = 530
        self.snapshot(3521, {2653: 1, 2651: 1, 2645: 1, 2649: 1, 2656: 1, 2657: 1,
                             2527: 0, 2528: 0, 2529: 0, 2533: 0, 2534: 0, 2535: 0})
        status = self.match.snapshot(self.world)
        self.assertEqual(status["status"], "awaiting_world_states")
        self.assertEqual(status["objectives"], {})
        self.assertNotIn("personal_standard", status)
        self.assertEqual(self.events, [])

    def test_terokkar_publishes_the_lock_clock_after_all_its_digits_arrive(self):
        self.world.map_id = 530
        self.snapshot(3519, {2620: 0, 2767: 1, 2509: 6, 2512: 0, 2510: 0,
                             2621: 5, 2622: 0, 2683: 1, 2684: 1, 2688: 1, 2694: 1, 2691: 1})
        first = self.match.snapshot(self.world)
        self.assertEqual(first["battlefield"], "terokkar_forest")
        self.assertEqual(first["objectives"], {
            "phase": "locked", "locked_by": "alliance", "lock_remaining_minutes": 360,
            "alliance_towers": 5, "horde_towers": 0, "northwest_tower": "alliance",
            "north_tower": "alliance", "northeast_tower": "alliance", "southeast_tower": "alliance",
            "south_tower": "alliance",
        })
        for field, value in ((2512, 5), (2510, 9)):
            self.match.observe_world_state(self.world, field, value)
        self.assertEqual(self.match.snapshot(self.world)["objectives"]["lock_remaining_minutes"], 360)
        self.assertEqual(len(self.events), 1)
        self.match.observe_world_state(self.world, 2509, 5)
        self.assertEqual(self.events[-1][1]["objective"], "lock_remaining_minutes")
        self.assertEqual(self.events[-1][1]["value"], 359)

        self.match.observe_world_state(self.world, 2620, 1)
        self.match.observe_world_state(self.world, 2767, 0)
        unlocked = self.match.snapshot(self.world)["objectives"]
        self.assertEqual(unlocked["phase"], "contesting")
        self.assertNotIn("lock_remaining_minutes", unlocked)

    def test_terokkar_leaves_default_locked_icons_unobserved(self):
        self.world.map_id = 530
        self.snapshot(3519, {2620: 0, 2767: 1, 2621: 5, 2622: 0, 2509: 0, 2510: 0, 2512: 5})
        status = self.match.snapshot(self.world)
        self.assertEqual(status["status"], "awaiting_world_states")
        self.assertEqual(status["objectives"], {})
        self.assertEqual(self.events, [])

    def test_silithus_tracks_counters_and_the_local_players_silithyst(self):
        self.world.map_id = 1
        self.world.char_guid = 7
        combat = SimpleNamespace(auras={9: {0: (0, {"spell_id": 29519})}}, complete_auras=set())
        self.world.play = SimpleNamespace(combat=combat)
        self.snapshot(1377, {2313: 0, 2314: 0, 2317: 200})
        status = self.match.snapshot(self.world)
        self.assertEqual(status["battlefield"], "silithus")
        self.assertEqual(status["objectives"], {
            "alliance_silithyst": 0, "horde_silithyst": 0, "silithyst_goal": 200,
        })
        self.assertIsNone(status["personal_silithyst"]["carrying"])

        combat.complete_auras.add(7)
        combat.auras[7] = {0: (0, {"spell_id": 29519})}
        self.assertEqual(self.match.snapshot(self.world)["personal_silithyst"],
                         {"carrying": True, "traces_of_silithyst": False})
        combat.auras[7][0] = (0, {"spell_id": 29534})
        self.match.observe_world_state(self.world, 2313, 1)
        self.assertEqual(self.match.snapshot(self.world)["objectives"]["alliance_silithyst"], 0)
        self.match.observe_world_state(self.world, 2314, 0)
        self.match.observe_world_state(self.world, 2317, 200)
        status = self.match.snapshot(self.world)
        self.assertEqual(status["objectives"]["alliance_silithyst"], 1)
        self.assertEqual(status["personal_silithyst"], {"carrying": False, "traces_of_silithyst": True})
        self.assertEqual(self.events[-1][1]["objective"], "alliance_silithyst")
        self.assertEqual(self.events[-1][1]["field_id"], 2313)

        for field, value in ((2313, 0), (2314, 0), (2317, 0)):
            self.match.observe_world_state(self.world, field, value)
        self.assertEqual(len(self.events), 2)
        self.snapshot(440, {0x914: 0})
        status = self.match.snapshot(self.world)
        self.assertEqual(status["status"], "outside")
        self.assertEqual(status["objectives"], {})
        self.assertNotIn("personal_silithyst", status)

    def test_silithus_default_world_states_do_not_show_an_active_race(self):
        self.world.map_id = 1
        self.snapshot(1377, {2313: 0, 2314: 0, 2317: 0})
        status = self.match.snapshot(self.world)
        self.assertEqual(status["status"], "awaiting_world_states")
        self.assertEqual(status["objectives"], {})
        self.assertNotIn("personal_silithyst", status)
        self.assertEqual(self.events, [])
