import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import targeting
from wowcli.packet import ByteReader, guid_byte_seq, guid_mask_bits


ME, ALLY, NPC = cli.player_guid(3), cli.player_guid(5), 0xF130000001000007
FIELD = cli.UF_UNIT_TARGET


class TargetingTests(unittest.TestCase):
    def setUp(self):
        w = cli.WorldClient.__new__(cli.WorldClient)
        w.char_guid, w.char_name, w.pos = ME, "Kargan", (0, 0, 0)
        w.group_members = {"gorvash": ALLY}
        w.social = SimpleNamespace(names={ALLY: "Gorvash"})
        w.play = SimpleNamespace(objs={g: cli.TrackedObject(g, 4 if g != NPC else 3) for g in (ME, ALLY, NPC)},
                                 _wait=lambda condition, timeout: condition())
        w.play.selection = targeting.Selection()
        w.play.objs[NPC].pos = (3, 4, 0)
        w.set_selection, w.emit = Mock(), Mock()
        self.world = w

    def select(self, guid, target):
        self.world.play.objs[guid].fields.update({FIELD: target & 0xFFFFFFFF, FIELD + 1: target >> 32})

    def run_command(self, line):
        command, *args = line.split()
        targeting.execute(self.world, FIELD, command, args)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_self_uses_the_current_position_after_travel_or_a_local_step(self):
        w = self.world
        w.set_selection.side_effect = lambda guid: self.select(ME, guid)
        w.play.objs[ME].pos = (-8914., -134., 80.)
        w.pos = (-9482., 70., 56.)
        selected = self.run_command("target self")["target"]
        self.assertEqual((selected["position"], selected["distance"]), (list(w.pos), 0.))
        self.run_command("focus self")
        w.pos = (-9477., 70., 56.)
        for view in (self.run_command("focus")["focus"], self.run_command("target-state")["target"]):
            self.assertEqual(view["position"], list(w.pos))
            self.assertEqual(view["distance"], 0.)
        w.pos = None
        self.assertIsNone(self.run_command("focus")["focus"]["position"])
        self.assertNotIn("distance", self.run_command("target-state")["target"])

    def test_assist_copies_the_visible_target_once_and_never_starts_an_attack(self):
        self.select(ALLY, NPC)
        self.select(NPC, ALLY)
        self.world.set_selection.side_effect = lambda guid: self.select(ME, guid)
        for arg in ("Gorvash", str(ALLY), "5"):
            view = self.run_command("target-state " + arg)
            self.assertEqual(view["source_guid"], str(ALLY))
            self.assertEqual(view["target"]["target_guid"], str(ALLY))
            self.assertEqual(view["target"]["distance"], 5)
        self.world.set_selection.assert_not_called()
        self.assertEqual(self.run_command("assist Gorvash")["status"], "selected")
        self.assertEqual(self.run_command("assist 5")["status"], "unchanged")
        self.world.set_selection.assert_called_once_with(NPC)
        self.assertEqual(self.run_command("assist")["target"]["guid"], str(ALLY))
        self.assertEqual(self.run_command("target clear")["status"], "cleared")
        self.assertEqual(self.run_command("target-state")["status"], "no_target")

    def test_hidden_or_missing_targets_keep_the_selection(self):
        self.assertEqual(self.run_command("assist")["status"], "no_source")
        self.select(ME, ALLY)
        for arg, reason in (("Missing", "unknown_source"), ("7", "source_not_visible"), ("5", "no_target")):
            self.assertEqual(self.run_command("assist " + arg)["status"], reason)
        self.select(ALLY, 123)
        self.assertEqual(self.run_command("assist")["status"], "target_not_visible")
        self.assertEqual(self.run_command("target-state 5")["target"], {"guid": "123", "visible": False})
        self.assertEqual(self.run_command("target-state")["target"]["guid"], str(ALLY))
        self.world.set_selection.assert_not_called()

    def test_focus_tracks_one_unit_without_changing_selection(self):
        w = self.world
        w.unit_focus_guid = None
        w.party = SimpleNamespace(group={"members": [{"guid": str(ALLY), "name": "Gorvash"}]})
        w.social.names.clear()
        self.select(ME, ALLY)
        self.select(ALLY, NPC)
        self.assertEqual(self.run_command("focus"), {"status": "empty", "focus": None})
        self.assertEqual(self.run_command("focus Gorvash")["status"], "set")
        self.select(ME, NPC)
        view = self.run_command("focus")
        self.assertEqual(view["status"], "observed")
        self.assertEqual(view["focus"]["guid"], str(ALLY))
        self.assertEqual(view["focus"]["target_guid"], str(NPC))
        self.assertEqual(view["focus"]["name"], "Gorvash")
        self.assertEqual(self.run_command("target-state")["target"]["guid"], str(NPC))
        w.play.objs[12345] = cli.TrackedObject(12345, 5)
        w.harness_guid = {"go": 12345}
        for arg, reason in (("Missing", "unknown_target"), ("7", "not_visible"), ("go", "not_a_unit")):
            view = self.run_command("focus " + arg)
            self.assertEqual(view["status"], reason)
            self.assertEqual(view["focus"]["guid"], str(ALLY))
        w.play.objs.pop(ALLY)
        self.assertEqual(self.run_command("focus"), {"status": "not_visible",
                                                    "focus": {"guid": str(ALLY), "visible": False}})
        self.assertEqual(self.run_command("focus clear"), {"status": "cleared", "focus": None})
        with self.assertRaisesRegex(ValueError, "focus"):
            self.run_command("focus 3 5")
        w.set_selection.assert_not_called()

    def test_focus_does_not_cross_maps_or_characters(self):
        with patch("wowcli.cli.socket.create_connection"):
            world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        world.send_packet, world.emit = Mock(), Mock()
        world.unit_focus_guid = NPC
        world.auto(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 4, 1, 0, 0, 0))
        self.assertIsNone(world.unit_focus_guid)
        world.unit_focus_guid = ALLY
        world.reset_character_state()
        self.assertIsNone(world.unit_focus_guid)

    def test_dismiss_only_matching_target_once_and_preserve_focus(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid, w.unit_focus_guid = ME, NPC
        w.emit, w.send_packet = Mock(), Mock()
        me = w.play.objs[ME] = cli.TrackedObject(ME, 4)
        me.fields.update({FIELD: NPC & 0xFFFFFFFF, FIELD + 1: NPC >> 32})
        first = guid_mask_bits(NPC, (2, 3, 7, 5, 4, 6, 0, 1)) + guid_byte_seq(NPC, (2, 1, 3, 0, 7, 4, 6, 5))
        second = guid_mask_bits(NPC, (6, 2, 0, 4, 7, 1, 3, 5)) + guid_byte_seq(NPC, (4, 0, 3, 5, 2, 7, 6, 1))
        w.set_selection(ALLY)
        w.send_packet.reset_mock()
        w.auto(targeting.BREAK_TARGET, first)
        w.send_packet.assert_not_called()
        w.play.selection.observe(ALLY)
        w.auto(targeting.BREAK_TARGET, first)
        w.auto(targeting.CLEAR_TARGET, second)
        w.send_packet.assert_called_once_with(cli.CMSG_SET_SELECTION, bytes(1))
        self.assertEqual(w.play.selection.last_break["reason"], "break_target")
        self.assertEqual(w.unit_focus_guid, NPC)
        self.assertEqual(me.u64(FIELD), NPC)
        w.play.selection.observe(0)
        w.auto(targeting.CLEAR_TARGET, second)
        self.assertEqual(w.play.selection.last_break["reason"], "clear_target")
        self.assertEqual(w.send_packet.call_count, 2)
        self.assertFalse(w.play.errors)

    def test_dismissal_ignores_other_selections_and_invalid_messages(self):
        w = self.world
        self.select(ME, ALLY)
        packet = bytes.fromhex("ff 02 03 05 00 09 04 06 07")
        w.play.selection.receive(w, FIELD, targeting.BREAK_TARGET, ByteReader(packet))
        w.set_selection.assert_not_called()
        with self.assertRaises(ValueError):
            w.play.selection.receive(w, FIELD, targeting.CLEAR_TARGET, ByteReader(bytes(1)))
        with self.assertRaises(ValueError):
            w.play.selection.receive(w, FIELD, targeting.BREAK_TARGET, ByteReader(packet + b"x"))
        self.assertNotIn("last_break", self.run_command("target-state"))
        w.play.selection.last_break = {"target_guid": str(NPC)}
        self.assertEqual(self.run_command("target-state")["last_break"]["target_guid"], str(NPC))
        self.assertNotIn("last_break", self.run_command("target-state Gorvash"))

    def test_confirmation_uses_the_local_selection_field(self):
        self.select(ALLY, NPC)
        for text in ("target self", "target Gorvash", "target " + str(NPC), "assist Gorvash"):
            result = self.run_command(text)
            self.assertTrue(result["request_sent"])
            self.assertEqual(result["status"], "unconfirmed")
            self.assertIsNone(result["target"])
        self.world.set_selection.assert_called_with(NPC)
        self.assertEqual(self.run_command("target Missing")["status"], "unknown_target")
        for bad in ("target", "assist 3 4", "target-state 2 3", "target -1", "target " + str(1 << 64)):
            with self.assertRaises(ValueError):
                self.run_command(bad)
