import json
import struct
import unittest
from unittest.mock import Mock, call, patch

from wowcli.gameplay import cutscenes


class CutsceneTests(unittest.TestCase):
    def setUp(self):
        self.world = Mock()
        self.world.client_catalog.cinematic_cameras.return_value = [{"id": 142, "asset": "camera.m2"}]
        self.playback = cutscenes.Cutscenes()
        clock = patch.object(cutscenes, "monotonic", return_value=10.)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def trigger(self, opcode, cutscene_id):
        self.playback.receive(self.world, opcode, struct.pack("<I", cutscene_id))

    def last(self, event):
        self.assertEqual(self.world.emit.call_args.args, (event,))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_camera_and_movie_can_be_selected_and_finish_separately(self):
        self.trigger(cutscenes.TRIGGER_CINEMATIC, 81)
        self.assertEqual(self.last("cutscene_started")["cameras"], [{"id": 142, "asset": "camera.m2"}])
        self.trigger(cutscenes.TRIGGER_MOVIE, 14)
        self.assertEqual(self.last("cutscene_started")["id"], 14)
        self.playback.execute(self.world, ["skip"])
        self.assertEqual(self.last("cutscene_result")["status"], "select_kind")
        self.playback.execute(self.world, ["skip", "movie"])
        self.assertEqual(self.last("cutscene_result")["reason"], "manual")
        self.clock.return_value = 13.
        self.playback.tick(self.world)
        self.playback.tick(self.world)
        self.assertEqual(self.world.send_packet.call_args_list,
                         [call(cutscenes.NEXT_CAMERA, b""), call(cutscenes.COMPLETE["movie"], b""),
                          call(cutscenes.COMPLETE["cinematic"], b"")])
        self.playback.execute(self.world, ["status", "limit=2"])
        report = self.last("cutscene_state")
        self.assertEqual(report["active"], [])
        self.assertEqual([(row["id"], row["reason"]) for row in report["recent"]],
                         [(14, "manual"), (81, "automatic")])

    def test_repeated_movie_replaces_the_single_active_request(self):
        self.trigger(cutscenes.TRIGGER_MOVIE, 14)
        self.clock.return_value = 12.
        self.trigger(cutscenes.TRIGGER_MOVIE, 117)
        self.clock.return_value = 13.
        self.playback.tick(self.world)
        self.world.send_packet.assert_not_called()
        self.playback.execute(self.world, ["status"])
        report = self.last("cutscene_state")
        self.assertEqual([row["status"] for row in report["recent"]], ["active", "superseded"])
        self.assertEqual(report["active"][0]["id"], 117)
        self.assertEqual(report["active"][0]["remaining_ms"], 2000)
