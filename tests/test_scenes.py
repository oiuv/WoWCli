import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli, session
from wowcli.gameplay import scenes


def playback(instance=123, flags=1):
    return struct.pack("<fffBBIfIII", 2, 3, 1, 4, 0, flags, 1.25, 46, instance, 190)


class SceneTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.emit = Mock()
        self.world.send_packet = Mock()

    def event(self, expected):
        call = self.world.emit.call_args
        self.assertEqual(call.args[0], expected)
        return json.loads(call.kwargs["data"])

    def command(self, line, event="scene_result"):
        cli.run_verb(self.world, None, line, strict=True)
        return self.event(event)

    def test_status_and_completion_use_the_active_instance_once(self):
        self.assertIn(scenes.USAGE, session.COMMAND_HELP["Quests"])
        self.world.auto(0x1C3A, playback(0x12345678))
        scene = self.event("scene_started")
        self.assertEqual(scene, {
            "instance_id": 0x12345678, "scene_id": 46, "package_id": 190, "flags": 1, "skippable": True,
            "position": [1, 2, 3], "orientation": 1.25, "transport_guid": None,
        })
        self.assertEqual(self.command("scene status", "scene_state"), {"active": [scene]})
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.command("scene complete")["status"], "sent")
        self.assertEqual(self.command("scene complete 305419896")["status"], "not_active")
        self.world.send_packet.assert_called_once_with(0x0087, b"\0\x78\x56\x34\x12")

    def test_package_only_with_transport_and_omitted_optional_fields(self):
        packet = struct.pack("<fffBBII", 2, 3, 1, 0xB4, 0, 4, 9)
        self.world.auto(scenes.PLAY, packet)
        self.assertEqual(self.event("scene_started"), {
            "instance_id": 4, "scene_id": 0, "package_id": 9, "flags": 0, "skippable": True,
            "position": [1, 2, 3], "orientation": 0, "transport_guid": None,
        })
        packet = struct.pack("<fffBB3BII", 2, 3, 1, 0xB5, 0x24, 0x21, 0x11, 0x31, 5, 9)
        self.world.auto(scenes.PLAY, packet)
        self.assertEqual(self.event("scene_started")["transport_guid"], str(0x3000000000200010))

    def test_multiple_scenes_selection_skip_protection_and_server_cancel(self):
        self.world.auto(scenes.PLAY, playback(1, flags=5))
        self.world.auto(scenes.PLAY, playback(2))
        self.assertEqual(self.command("scene skip"), {"status": "select_instance", "action": "skip",
                                                       "instance_ids": [1, 2]})
        self.assertEqual(self.command("scene skip 1")["status"], "not_skippable")
        self.assertEqual(self.command("scene complete 46")["status"], "not_active")
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.command("scene skip 2")["status"], "sent")
        self.world.send_packet.assert_called_once_with(0x1087, b"\0\2\0\0\0")
        self.world.auto(0x120E, b"\0\2\0\0\0")
        self.assertEqual(self.event("scene_stopped"), {"instance_id": 2})
        self.assertEqual(self.command("scene", "scene_state")["active"][0]["instance_id"], 1)
        self.world.auto(0x120E, b"\0\1\0\0\0")
        self.assertEqual(self.command("scene complete")["status"], "not_active")

    def test_invalid_input_and_logout(self):
        self.world.auto(scenes.PLAY, playback(1))
        for args in ("status 1", "play", "skip 0", "skip abc", "complete 4294967296", "complete 1 2"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.command("scene " + args)
        self.world.auto(cli.SMSG_LOGOUT_COMPLETE, b"")
        self.assertEqual(self.command("scene complete")["status"], "not_active")
        self.world.send_packet.assert_not_called()

    def test_bad_packets_do_not_change_the_active_scene(self):
        self.world.auto(scenes.PLAY, playback(42))
        with patch("wowcli.cli.log"):
            for packet in (playback(0), playback(1)[:-1], playback(2) + b"\0"):
                self.world.auto(scenes.PLAY, packet)
            self.world.auto(scenes.CANCEL, b"\0\x2a\0\0\0\0")
        self.assertEqual(self.command("scene complete")["instance_id"], 42)
        self.world.send_packet.assert_called_once_with(scenes.COMPLETE, b"\0\x2a\0\0\0")
