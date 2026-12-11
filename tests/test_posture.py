import json
import struct
import unittest
from unittest.mock import Mock, call

from wowcli.cli import MSG_MOVE_START_FORWARD, PlayState, TrackedObject, UF_UNIT_BYTES_1, WorldClient, run_verb
from wowcli.gameplay import posture


class PostureTests(unittest.TestCase):
    def setUp(self):
        self.world = WorldClient.__new__(WorldClient)
        self.world.char_guid = 99
        self.world.move_guid = None
        self.world.emit = Mock()
        self.world.send_packet = Mock()
        self.world._move_ts = lambda: 1
        self.world._transport_tuple = lambda: None
        self.world.play = PlayState(self.world)
        self.player = TrackedObject(guid=99, typeid=4)
        self.world.play.objs[99] = self.player

    def result(self, event):
        invocation = self.world.emit.call_args
        self.assertEqual(invocation.args, (event,))
        return json.loads(invocation.kwargs["data"])

    def test_pose_waits_for_realm_and_preserves_other_unit_bytes(self):
        self.player.fields[UF_UNIT_BYTES_1] = 0x12340000

        def wait(predicate, _timeout):
            self.assertFalse(predicate())
            self.world.play._on_packet(posture.UPDATE, b"\x08")
            return predicate()

        self.world.play._wait = wait
        run_verb(self.world, None, "kneel", strict=True)
        self.world.send_packet.assert_called_once_with(posture.CHANGE, struct.pack("<I", 8))
        self.assertEqual(self.player.u32(UF_UNIT_BYTES_1), 0x12340008)
        self.assertEqual(self.result("posture_result"),
                         {"posture": "kneeling", "posture_id": 8, "status": "confirmed", "requested": "kneel"})

        run_verb(self.world, None, "kneel", strict=True)
        self.assertEqual(self.result("posture_result")["status"], "already_set")
        self.world.send_packet.assert_called_once()
        run_verb(self.world, None, "posture", strict=True)
        self.assertEqual(self.result("posture"), {"posture": "kneeling", "posture_id": 8})

    def test_unconfirmed_request_leaves_last_observed_pose(self):
        self.world.play._wait = lambda predicate, _timeout: predicate()
        run_verb(self.world, None, "sleep", strict=True)
        self.assertEqual(self.result("posture_result"),
                         {"posture": "standing", "posture_id": 0, "status": "unconfirmed", "requested": "sleep"})

    def test_moving_a_seated_player_sends_stand_first(self):
        self.player.fields[UF_UNIT_BYTES_1] = posture.SIT
        WorldClient.move_forward(self.world, (1, 2, 3), 0, start=True)
        calls = self.world.send_packet.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], call(posture.CHANGE, struct.pack("<I", 0)))
        self.assertEqual(calls[1].args[0], MSG_MOVE_START_FORWARD)

        self.world.send_packet.reset_mock()
        self.world.move_guid = 100
        WorldClient.move_forward(self.world, (1, 2, 3), 0, start=True)
        self.assertEqual([invocation.args[0] for invocation in self.world.send_packet.call_args_list],
                         [MSG_MOVE_START_FORWARD])
