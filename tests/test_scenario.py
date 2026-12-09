import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli import scenario_data
from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import scenario, scenario_poi


STATE_PACKET = bytes.fromhex("0400000015000000020000003a00000001000000000000000300000000002ffed000cc008e000000bd79000000f1df44332211aa44226657889b79138d4b0000")
PROGRESS_PACKET = bytes.fromhex("f7de10bd8857df9b228e000000cc8d4b0000aa443322117900000013447900f166")


class ScenarioPacketsTests(unittest.TestCase):
    def test_state_and_incremental_progress_decode_same_record(self):
        state, records = scenario.decode_state(ByteReader(STATE_PACKET))
        self.assertEqual(state, {
            "max_wave": 4, "timer": 21, "medal": 2, "scenario_id": 58, "wave": 1,
            "bonus_data_count": 0, "stage": 3,
        })
        self.assertEqual(records, [{
            "objective_id": 19341, "actor_guid": "9905781000623891218", "quantity": 139612545382919066,
            "flags": 0, "packed_date": 0x11223344, "elapsed_since_start": 142,
            "elapsed_since_create": 121,
        }])
        self.assertEqual(scenario.decode_progress(ByteReader(PROGRESS_PACKET)), records[0])
        with self.assertRaisesRegex(ValueError, "trailer"):
            scenario.decode_progress(ByteReader(PROGRESS_PACKET + b"\x00"))

    def test_waiting_state_with_no_progress_rows(self):
        packet = struct.pack("<6Ii", 0, 0, 0, 58, 0, 0, -1) + b"\x00\x00\x00"
        state, records = scenario.decode_state(ByteReader(packet))
        self.assertEqual(state["stage"], -1)
        self.assertEqual(records, [])


def marker_reply():
    header = BitWriter()
    header.bits(2, 21)
    for count in (1, 2):
        header.bits(1, 19)
        header.bits(count, 21)
    stage = struct.pack("<11i", 0, 0, 1229, 2253, -1139, 0, 0, 1005, 0, 878, 21994)
    bonus = struct.pack("<13i", 7, 1, 1235, 2198, -1056, 2200, -1058, 0, 0, 1005, 0, 878, 32820)
    return header.flush() + stage + bonus


class ScenarioMapMarkerTests(unittest.TestCase):
    def test_decode_preserves_order_and_signed_coordinates(self):
        rows = scenario_poi.decode_reply(ByteReader(marker_reply()))
        self.assertEqual(rows[21994][0]["points"], [{"x": 2253, "y": -1139}])
        self.assertEqual(rows[32820], [{
            "blob_index": 7, "floor": 1, "world_effect_id": 1235,
            "points": [{"x": 2198, "y": -1056}, {"x": 2200, "y": -1058}],
            "player_condition_id": 0, "map_id": 1005, "world_map_area_id": 878,
        }])
        self.assertEqual(scenario_poi.decode_reply(ByteReader(bytes(3))), {})
        with self.assertRaisesRegex(ValueError, "size"):
            scenario_poi.decode_reply(ByteReader(marker_reply() + b"\x00"))


class ScenarioTrackerTests(unittest.TestCase):
    def setUp(self):
        def objective(criterion, tree):
            return {"criterion_id": criterion, "tree_id": tree, "name": str(criterion), "required_count": 1}

        self.events = []
        details = {
            "name": "Arena", "stages": {
                0: {"name": "Round 1", "objectives": [objective(20810, 24762), objective(19336, 21324)]},
                1: {"name": "Round 2", "objectives": [objective(20810, 24763), objective(19337, 21326)]},
            },
        }
        catalog = SimpleNamespace(
            scenario_details=lambda scenario_id: details, scenario_markers={},
            lookup=lambda kind, dungeon_id: {"map_id": 1031 if dungeon_id == 511 else 43},
        )
        self.world = SimpleNamespace(
            map_id=1031, client_catalog=catalog,
            emit=lambda event, data: self.events.append((event, json.loads(data))),
        )
        self.tracker = scenario.Scenario()

    def state(self, stage):
        row = {"scenario_id": 58, "stage": stage}
        with patch.object(scenario, "decode_state", return_value=(row, [])):
            self.tracker.receive(self.world, scenario.STATE, None)

    def progress(self, objective, flags=0):
        row = {"objective_id": objective, "quantity": 1, "flags": flags}
        with patch.object(scenario, "decode_progress", return_value=row):
            self.tracker.receive(self.world, scenario.PROGRESS, None)

    def test_stage_scopes_shared_objective_and_routes_late_boss_credit(self):
        self.state(0)
        self.progress(20810)
        self.state(1)
        self.progress(19336)
        snapshot = self.tracker.snapshot(self.world)
        self.assertEqual([row["complete"] for row in snapshot["previous_stages"][0]["objectives"]], [True, True])
        self.assertEqual([row["complete"] for row in snapshot["stage_details"]["objectives"]], [None, None])
        self.progress(24763)
        self.progress(19337)
        self.assertEqual(self.tracker.snapshot(self.world)["status"], "active")
        self.progress(24763, flags=scenario.REMOVED)
        self.assertIsNone(self.tracker.snapshot(self.world)["stage_details"]["objectives"][0]["quantity"])

    def test_only_matching_instance_reward_settles_and_worldport_resets_active_stage(self):
        self.state(1)
        self.tracker.observe_completion(self.world, {"dungeon_id": 999})
        self.assertEqual(self.tracker.snapshot(self.world)["status"], "active")
        self.tracker.observe_completion(self.world, {"dungeon_id": 511})
        self.assertEqual(self.tracker.snapshot(self.world)["status"], "completed")
        self.assertEqual(self.events[-1][0], "scenario_completion")
        self.tracker.reset()
        self.world.map_id = 0
        status = self.tracker.snapshot(self.world)
        self.assertEqual(status["status"], "unobserved")
        self.assertEqual(status["last_completion"]["dungeon_id"], 511)

    def test_bonus_progress_is_separate_and_persists_across_regular_stages(self):
        self.state(0)
        self.tracker.details["bonus_steps"] = {
            565: {"order": 3, "name": "Bonus", "tree_id": 32818, "tree_ids": [32818, 32820],
                  "objectives": [{"criterion_id": 23350, "tree_id": 32820,
                                  "name": "Timed objective", "required_count": 1}]},
        }
        self.assertIsNone(self.tracker.snapshot(self.world)["bonus_steps"][0]["objectives"][0]["quantity"])
        self.progress(23350)
        event, row = self.events[-1]
        self.assertEqual((event, row["stage"], row["bonus_step_id"]), ("scenario_progress", None, 565))
        self.state(1)
        snapshot = self.tracker.snapshot(self.world)
        self.assertTrue(snapshot["bonus_steps"][0]["objectives"][0]["complete"])
        self.assertEqual(snapshot["previous_stages"], [])
        self.assertIsNone(snapshot["stage_details"]["objectives"][0]["quantity"])
        self.progress(23350, flags=scenario.REMOVED)
        self.assertIsNone(self.tracker.snapshot(self.world)["bonus_steps"][0]["objectives"][0]["complete"])

    def test_marker_request_associates_results_with_the_current_and_bonus_steps(self):
        self.state(0)
        self.tracker.details["stages"][0]["tree_ids"] = [21993, 21994]
        self.tracker.details["stages"][1]["tree_ids"] = [21995, 21996]
        self.tracker.details["bonus_steps"] = {
            565: {"order": 3, "name": "Bonus", "tree_ids": [32818, 32820], "objectives": []},
        }
        packet = marker_reply()
        sent = []

        def wait(predicate, timeout):
            self.tracker.receive(self.world, scenario_poi.REPLY, ByteReader(packet))
            return predicate()

        self.world.play = SimpleNamespace(_wait=wait)
        self.world.send_packet = lambda opcode, body: sent.append((opcode, body))
        self.tracker.execute_pois(self.world, BitWriter, [])
        self.assertEqual(sent, [(scenario_poi.REQUEST, bytes.fromhex("000010") +
                                 struct.pack("<4I", 21993, 21994, 32818, 32820))])
        event, data = self.events[-1]
        self.assertEqual(event, "scenario_pois")
        self.assertEqual(data["status"], "confirmed")
        self.assertEqual([entry["sections"] for entry in data["markers"]], [
            [{"stage": 0, "name": "Round 1"}], [{"bonus_step_id": 565, "name": "Bonus"}],
        ])

    def test_local_markers_only_fill_missing_groups(self):
        self.state(0)
        self.tracker.details["stages"][0]["tree_ids"] = [21994, 32820]
        self.world.client_catalog.scenario_markers = {
            21994: [{"blob_index": 999}], 32820: [{"blob_index": 123}],
        }
        packet = BitWriter()
        packet.bits(1, 21)
        packet.bits(1, 19)
        packet.bits(1, 21)
        body = packet.flush() + struct.pack("<11i", 7, 0, 0, 2253, -1139, 0, 0, 1005, 0, 878, 21994)

        def wait(predicate, timeout):
            self.tracker.receive(self.world, scenario_poi.REPLY, ByteReader(body))
            return predicate()

        self.world.play = SimpleNamespace(_wait=wait)
        self.world.send_packet = lambda opcode, payload: None
        data = self.tracker._pois(self.world, BitWriter, False)
        first, second = data["markers"]
        self.assertEqual((first["source"], first["markers"][0]["blob_index"]), ("realm", 7))
        self.assertEqual((second["source"], second["markers"][0]["blob_index"]), ("local_world_data", 123))


class ScenarioMarkerExportTests(unittest.TestCase):
    def test_extracts_only_marker_tables_and_sorts_vertices(self):
        statements = b"""INSERT INTO other_table VALUES (99,2,4);
INSERT INTO scenario_poi VALUES (32820,7,1,1005,878,1,0,0,1235,9,18414);
INSERT INTO scenario_poi_points VALUES
(32820,1,3,2202,-1055,18414),
(32820,1,1,2198,-1056,18414),
(9,1,1,0,0,18414);
"""
        markers = scenario_data.export_markers(statements.splitlines())
        self.assertEqual(markers, {"build": 18414, "markers": {"32820": [{
            "blob_index": 7, "floor": 1, "world_effect_id": 1235, "map_id": 1005,
            "world_map_area_id": 878, "player_condition_id": 9,
            "points": [{"x": 2198, "y": -1056}, {"x": 2202, "y": -1055}],
        }]}})
