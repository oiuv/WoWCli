import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import challenge_mode as challenge, pvp, start_timer


class ChallengeModeTests(unittest.TestCase):
    def setUp(self):
        self.mode = challenge.ChallengeMode()
        self.world = SimpleNamespace(
            map_id=1001, dungeon_difficulty=challenge.DIFFICULTY, emit=Mock(),
            challenge_mode=self.mode, pvp_match=pvp.PvpMatch(),
            client_catalog=SimpleNamespace(lookup=lambda kind, number: {"name": "Scarlet Halls"},
                                           challenge_medal_times={1001: {"gold": 780000}}),
            scenario=SimpleNamespace(snapshot=lambda world: {"status": "active", "map_id": 1001, "scenario_id": 52}),
        )

    def test_countdown_timing_stop_and_settlement(self):
        self.assertEqual(self.mode.snapshot(self.world)["status"], "ready")
        with patch.object(challenge, "monotonic", return_value=100):
            start_timer.receive(self.world, ByteReader(struct.pack("<III", 30, 30, 0)))
            self.assertEqual(self.mode.snapshot(self.world)["status"], "ready")
            self.assertIsNone(self.world.pvp_match.start_countdown)
            start_timer.receive(self.world, ByteReader(struct.pack("<III", 5, 5, 1)))
        with patch.object(challenge, "monotonic", return_value=101):
            self.assertEqual(self.mode.snapshot(self.world)["timer"]["remaining_ms"], 4000)
            self.mode.receive(self.world, challenge.START, ByteReader(struct.pack("<II", 123, 1)))
        with patch.object(challenge, "monotonic", return_value=102):
            self.assertEqual(self.mode.snapshot(self.world)["timer"]["elapsed_ms"], 13300)
            self.mode.receive(self.world, challenge.STOP, ByteReader(b"\0" + struct.pack("<I", 1)))
        self.assertEqual(self.mode.snapshot(self.world)["status"], "stopped")

        bits = BitWriter()
        bits.bits(1, 21)
        bits.bits(1, 20)
        packet = (struct.pack("<IIII", 10000, 1001, 3, 14000) + bits.flush()
                  + struct.pack("<IIIii", 396, 25, 2449, 5, -7))
        self.mode.receive(self.world, challenge.COMPLETE, ByteReader(packet))
        result = self.mode.snapshot(self.world)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["timer"]["elapsed_ms"], 14000)
        self.assertEqual(result["completion"]["currencies"], [{"id": 396, "amount": 25}])
        self.assertEqual(result["completion"]["items"][0]["random_property"], -7)
        self.assertEqual(result["completion"]["medal"], "gold")
        self.mode.reset()
        self.world.map_id = 0
        self.assertEqual(self.mode.snapshot(self.world)["status"], "unobserved")
        self.assertEqual(self.mode.snapshot(self.world)["last_completion"], result["completion"])

    def test_enemy_forces_use_the_realms_total_and_bosses_use_names(self):
        self.world.scenario.snapshot = lambda world: {
            "status": "active", "map_id": 1001, "scenario_id": 52,
            "stage_details": {
                "objectives": [{"criterion_id": 19266, "name": "Houndmaster Braun", "required_count": 1},
                               {"criterion_id": 20048, "name": "", "required_count": 8}],
                "progress": [{"objective_id": 19266, "quantity": 1}, {"objective_id": 20048, "quantity": 8}],
            },
        }
        objectives = self.mode.snapshot(self.world)["objectives"]
        self.assertEqual(objectives["enemy_forces"]["required_count"], 50)
        self.assertEqual(objectives["enemy_forces"]["quantity"], 8)
        self.assertFalse(objectives["enemy_forces"]["complete"])
        self.assertEqual(objectives["bosses"][0]["name"], "Houndmaster Braun")
        self.assertTrue(objectives["bosses"][0]["complete"])
        self.assertIsNone(objectives["bosses"][1]["complete"])

    def test_initial_and_update_records_have_equivalent_meaning(self):
        bits = BitWriter()
        bits.bits(1, 19)
        bits.bits(1, 23)
        full = bits.flush() + struct.pack("<IIIIHI", 123, 3, 1001, 15600, 63, 13000)
        bits = BitWriter()
        bits.bits(1, 23)
        update = bits.flush() + struct.pack("<HIIIII", 63, 15600, 123, 1001, 13000, 3)

        first, = challenge.decode_records(challenge.RECORDS, ByteReader(full))
        later, = challenge.decode_records(challenge.RECORD_UPDATE, ByteReader(update))
        self.assertEqual(first, later)
        self.assertEqual(first["best_time_ms"], 13000)
        self.assertEqual(first["specialization_ids"], [63])
        with self.assertRaises(ValueError):
            challenge.decode_records(challenge.RECORDS, ByteReader(full + b"\0"))

    def test_query_distinguishes_no_records_from_timeout(self):
        received = False
        self.world.send_packet = Mock()

        def wait(ready, timeout):
            if received:
                self.mode.receive(self.world, challenge.RECORDS, ByteReader(bytes(3)))
            return ready()

        self.world.play = SimpleNamespace(_wait=wait)
        with patch.object(challenge, "emit_data") as emit:
            self.mode.execute(self.world, "challenge-records", ["1001"])
            self.assertEqual(emit.call_args.args[2]["status"], "unconfirmed")
            self.assertIsNone(emit.call_args.args[2]["records"])
            received = True
            self.mode.execute(self.world, "challenge-records", [])
            self.assertEqual(emit.call_args.args[2]["status"], "confirmed")
            self.assertEqual(emit.call_args.args[2]["records"], [])
        self.world.send_packet.assert_called_with(challenge.REQUEST_RECORDS, b"")
