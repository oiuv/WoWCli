import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.cli import ByteReader
from wowcli.gameplay import scenario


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
            scenario_details=lambda scenario_id: details,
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
