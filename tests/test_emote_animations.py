import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli import cli, command_help
from wowcli.gameplay import emote_animations
from wowcli.packet import ByteReader


SELF, OTHER, NPC = 0x0700000000000001, 0x0700000000000002, 0xF130000300000003


class EmoteAnimationTests(unittest.TestCase):
    def setUp(self):
        self.pose = 0
        self.world = SimpleNamespace(
            char_guid=SELF, resolve_target=int, send_packet=Mock(), emit=Mock(),
            emote_animations=emote_animations.Animations(),
            client_catalog=SimpleNamespace(emote_animations=lambda: {
                3: {"id": 3, "name": "ONESHOT_WAVE", "mode": "one_shot"},
                10: {"id": 10, "name": "STATE_DANCE", "mode": "pose"},
            }),
        )
        self.world.play = SimpleNamespace(
            _wait=Mock(side_effect=lambda condition, _: condition()),
            objs={
                SELF: SimpleNamespace(kind="player", guid=SELF, u32=lambda _: self.pose),
                OTHER: SimpleNamespace(kind="player", guid=OTHER, u32=lambda _: 0),
                NPC: SimpleNamespace(kind="unit", guid=NPC, u32=lambda _: 0),
            },
        )

    def hear(self, guid, code):
        self.world.emote_animations.receive(self.world, ByteReader(struct.pack("<IQ", code, guid)))

    def dispatch(self, line, event):
        cli.run_verb(self.world, None, line, strict=True)
        call = self.world.emit.call_args
        self.assertEqual(call.args, (event,))
        return json.loads(call.kwargs["data"])

    def test_one_shot_checks_sender_and_id_and_uses_a_uint32(self):
        self.hear(SELF, 3)

        def wait(check, timeout):
            self.assertFalse(check())
            self.hear(OTHER, 3)
            self.hear(SELF, 66)
            self.assertFalse(check())
            self.hear(SELF, 3)
            self.hear(OTHER, 66)
            return check()

        self.world.play._wait.side_effect = wait
        result = self.dispatch("emote-animate 3 wait=1", "emote_animation_result")
        self.world.send_packet.assert_called_once_with(0x1924, b"\x03\0\0\0")
        self.assertEqual((result["status"], result["kind"]), ("confirmed", "one_shot"))

    def test_pose_confirms_from_unit_state_and_repeated_selection_does_not_send(self):
        def switch(check, timeout):
            self.assertFalse(check())
            self.pose = 10
            return check()

        self.world.play._wait.side_effect = switch
        result = self.dispatch("emote-animate state_dance", "emote_animation_result")
        self.assertEqual((result["status"], result["kind"]), ("confirmed", "pose"))
        pose = self.dispatch("emote-animation-state", "emote_animation_state")["pose"]
        self.assertEqual(pose["id"], 10)
        result = self.dispatch("emote-animate 10", "emote_animation_result")
        self.assertEqual((result["status"], result["sent"]), ("already_active", False))
        self.world.send_packet.assert_called_once()

    def test_state_history_coalesces_an_npc_loop_but_keeps_player_actions(self):
        with patch("time.monotonic", side_effect=[10.0, 10.1, 10.2, 10.3, 10.4, 10.6]):
            self.hear(NPC, 3)
            self.hear(OTHER, 3)
            self.hear(NPC, 3)
            self.hear(OTHER, 3)
            self.hear(NPC, 1)
            self.hear(NPC, 3)
        row = self.dispatch(f"emote-animation-state {NPC}", "emote_animation_state")
        self.assertIsNone(row["pose"])
        self.assertEqual([r["animation"]["id"] for r in row["recent"]], [3, 1, 3])
        row = self.dispatch(f"emote-animation-state {OTHER}", "emote_animation_state")
        self.assertEqual(len(row["recent"]), 2)

    def test_packet_validation_and_help(self):
        with self.assertRaises(ValueError):
            self.world.emote_animations.receive(self.world, ByteReader(struct.pack("<IQ", 3, 0)))
        with self.assertRaises(ValueError):
            self.world.emote_animations.receive(self.world, ByteReader(struct.pack("<IQ", 3, SELF) + bytes(1)))
        for line in ("emote-animate", "emote-animate 3 wait=nan", "emote-animate unknown",
                     "emote-animate 4294967296", "emote-animation-state 1234"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                cli.run_verb(self.world, None, line, strict=True)
        self.world.send_packet.assert_not_called()
        for verb in emote_animations.COMMANDS:
            self.assertEqual(command_help.lookup([verb])["guides"], ["docs/social/contacts.md"])
