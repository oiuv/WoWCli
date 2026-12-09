import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import instance_activity, lfg_queue, lfg_queue_packets as lfg


def reward_packet():
    bits = BitWriter()
    bits.bits(2, 20)
    bits.bit(1)
    bits.bit(0)
    return (struct.pack("<4I", 3500, 0x06000102, 3050, 0x01000004) + bits.flush()
            + struct.pack("<8I", 396, 0, 0, 5, 51999, 0, 37590, 1))


def frame(code, priority):
    return struct.pack("<I", code) + b"\x45\x05\x72\xf1" + bytes([priority])


class InstanceActivityTests(unittest.TestCase):
    def setUp(self):
        self.guid = 0xF1000000720005
        self.world = SimpleNamespace(
            emit=Mock(), events=[], party=SimpleNamespace(group=None), map_id=389,
            lfg_queue=lfg_queue.LfgQueue(), instance_encounters=instance_activity.InstanceEncounters(),
            play=SimpleNamespace(objs={self.guid: SimpleNamespace(entry=61528)}),
            client_catalog=SimpleNamespace(lookup=lambda kind, id: {
                "name": {258: "Random Classic Dungeon", 4: "Ragefire Chasm"}[id],
            }),
        )

    def _run(self, command, event):
        run_verb(self.world, None, command, strict=True)
        call = self.world.emit.call_args
        self.assertEqual(call.args[0], event)
        return json.loads(call.kwargs["data"])

    def test_instance_frames_track_a_boss_without_claiming_completion(self):
        tracker = self.world.instance_encounters
        tracker.receive(self.world, ByteReader(frame(instance_activity.ENGAGE, 1)))
        result = self._run("instance-encounters", "instance_encounters")
        active, = result["active"]
        self.assertEqual((active["unit_guid"], active["unit_entry"], active["map_id"]),
                         (str(self.guid), 61528, 389))
        tracker.receive(self.world, ByteReader(frame(instance_activity.PRIORITY, 2)))
        self.assertEqual(self._run("instance-encounters", "instance_encounters")["active"][0]["priority"], 2)

        tracker.receive(self.world, ByteReader(frame(instance_activity.DISENGAGE, 0)))
        result = self._run("instance-encounters", "instance_encounters")
        self.assertEqual(result["active"], [])
        self.assertEqual(result["last_update"]["event"], "disengaged")
        self.assertIsNone(self._run("lfg-status", "lfg_status")["last_completion"])
        tracker.reset()
        self.assertEqual(self._run("instance-encounters", "instance_encounters")["status"], "unobserved")

    def test_lfg_reward_retains_normal_currency_units_and_dungeon_ids(self):
        tracker = self.world.lfg_queue
        tracker.receive(self.world, lfg.PLAYER_REWARD, ByteReader(reward_packet()))
        call = self.world.emit.call_args
        self.assertEqual(call.args[0], "lfg_completion")
        completion = json.loads(call.kwargs["data"])
        self.assertEqual((completion["status"], completion["queue_dungeon_id"], completion["dungeon_id"]),
                         ("completed", 258, 4))
        self.assertEqual((completion["queue_name"], completion["name"], completion["copper"], completion["experience"]),
                         ("Random Classic Dungeon", "Ragefire Chasm", 3500, 3050))
        self.assertEqual(completion["currencies"], [{"id": 396, "amount": 5, "flags": 0}])
        self.assertEqual(completion["items"], [{"id": 51999, "count": 1, "display_id": 37590}])
        self.assertIn(("lfg_completed", 4), self.world.events)
        self.assertEqual(self._run("lfg-status", "lfg_status")["last_completion"], completion)
        self.assertIsNone(self._run("lfg-status 17", "lfg_status")["last_completion"])

    def test_specific_dungeon_completion_needs_no_bonus_rewards(self):
        complete = lfg.decode_completion(ByteReader(struct.pack("<4I", 0, 0x01000004, 0, 0x01000004) + bytes(3)))
        self.assertEqual(complete, {"status": "completed", "queue_dungeon_id": 4, "dungeon_id": 4,
                                    "copper": 0, "experience": 0, "items": [], "currencies": []})
        with self.assertRaises(ValueError):
            lfg.decode_completion(ByteReader(reward_packet() + bytes(1)))
