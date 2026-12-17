import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli, command_help
from wowcli.gameplay import auto_repeat


# Auto Shot seen by both players and the cancellation seen by the observer.
HUNTER = 504403158265495556
OBSERVER = 504403158265495558
DUMMY = 17379524724484476656
SHOT = bytes.fromhex("46000000000000000004000201fd8000052800c40000b40000017f0078050f31"
                     "f1a9f0f13105f078a90f135b81000600090000000000000005014b0000000506")
CANCEL = bytes.fromhex("240605")


class AutoRepeatTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid, w.char_name = HUNTER, "Hunter"
        w.play.objs = {g: cli.TrackedObject(g, 4 if g != DUMMY else 3) for g in (HUNTER, OBSERVER, DUMMY)}
        w.unit_focus_guid = HUNTER
        w.emit, w.send_packet = Mock(), Mock()

    def run_line(self, line="auto-repeat-state"):
        cli.run_verb(self.world, None, line, strict=True)
        self.assertEqual(self.world.emit.call_args.args, (line.split()[0].replace("-", "_"),))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_release_real_shot_and_request_stop_without_claiming_success(self):
        w = self.world
        self.assertEqual(self.run_line()["status"], "unobserved")
        w.auto(cli.SMSG_SPELL_GO, SHOT)
        view = self.run_line()
        self.assertEqual((view["status"], view["spell_id"], view["target_guid"]), ("fired", 75, str(DUMMY)))
        self.assertGreaterEqual(view["age_ms"], 0)
        self.assertEqual(view["server_time_ms"], 8477459)
        w.play.auto_shot.add(DUMMY)
        self.assertEqual(self.run_line("auto-repeat-stop"), {"status": "stop_requested", "request_sent": True})
        self.assertFalse(w.play.auto_shot)
        self.assertEqual(self.run_line()["status"], "stop_requested")
        w.send_packet.assert_called_once_with(0x1272, b"")
        self.assertFalse(w.play.errors)
        self.assertIn("@focus", command_help.lookup(["auto-repeat-state"])["target_references"])

    def test_personal_combat_cancel_clears_automatic_shots(self):
        w = self.world
        w.auto(cli.SMSG_SPELL_GO, SHOT)
        w.play.auto_shot.add(DUMMY)
        w.auto(0x0534, b"")
        self.assertEqual(self.run_line()["status"], "fired")
        self.assertIn(DUMMY, w.play.auto_shot)
        w.auto(0x0E8B, b"")
        self.assertEqual(self.run_line()["status"], "forced_stop")
        self.assertFalse(w.play.auto_shot)
        w.auto(cli.SMSG_SPELL_GO, SHOT)
        self.assertEqual(self.run_line()["status"], "fired")
        w.send_packet.assert_not_called()

    def test_observer_watches_for_release_and_cancellation(self):
        w = self.world
        w.char_guid = OBSERVER
        w.play._wait = Mock(return_value=False)
        self.assertEqual(self.run_line("auto-repeat-state @focus wait=1")["status"], "timed_out")
        w.play._wait.side_effect = lambda *a, **kw: w.auto(cli.SMSG_SPELL_GO, SHOT)
        self.assertEqual(self.run_line("auto-repeat-state @focus wait=2")["status"], "fired")
        w.play._wait.side_effect = lambda *a, **kw: w.auto(auto_repeat.CANCEL, CANCEL)
        view = self.run_line("auto-repeat-state @focus wait=3")
        self.assertEqual((view["status"], view["unit_guid"]), ("cancelled", str(HUNTER)))
        self.assertEqual(self.run_line()["status"], "unobserved")
        w.play._wait.side_effect = lambda *a, **kw: w.play._forget(HUNTER)
        self.assertEqual(self.run_line("auto-repeat-state @focus wait=1")["status"], "left_view")
        w.auto(auto_repeat.CANCEL, CANCEL)
        self.assertFalse(w.play.auto_repeat.latest)
        w.send_packet.assert_not_called()

    def test_wand_other_spells_and_map_change(self):
        w = self.world
        spell = {"caster_guid": str(HUNTER), "target_guid": str(DUMMY), "server_time_ms": 123}
        w.play.auto_repeat.release(w, dict(spell, spell_id=5019))
        w.play.auto_repeat.release(w, dict(spell, spell_id=1978))
        self.assertEqual(self.run_line()["spell_id"], 5019)
        w.auto(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 10, 1, 20, 50, 0))
        self.assertEqual(self.run_line()["status"], "unobserved")

    def test_first_failure_cancels_immediately_and_retry_does_not_inherit_it(self):
        w = self.world
        repeat = w.play.auto_repeat
        repeat.start_rotation(w.play, 75, DUMMY)
        for _ in range(4):
            w.auto(cli.SMSG_CAST_FAILED, struct.pack("<IIB", 75, 50, 1))
        w.send_packet.assert_called_once_with(cli.CMSG_CANCEL_AUTO_REPEAT_SPELL, b"")
        records = [json.loads(call.kwargs["data"]) for call in w.emit.call_args_list
                   if call.args == ("auto_repeat_interrupted",)]
        self.assertEqual(records, [{"spell_id": 75, "target_guid": str(DUMMY), "reason": 50,
                                    "reason_name": "LINE_OF_SIGHT", "cast_sequence": 1, "stop_requested": True}])
        self.assertEqual(repeat.failure_for(DUMMY), 50)
        self.assertIsNone(repeat.failure_for(OBSERVER))
        w.play._stop_repeat(DUMMY)
        w.send_packet.assert_called_once()
        self.assertFalse(w.play.auto_shot)
        repeat.start_rotation(w.play, 75, DUMMY)
        self.assertIsNone(repeat.failure_for(DUMMY))
        self.assertTrue(w.play.cast_fail)
        w.play._stop_repeat(DUMMY)
        self.assertEqual(w.send_packet.call_count, 2)

    def test_manual_shots_other_spells_and_late_failures_do_not_stop_a_rotation(self):
        w = self.world
        repeat = w.play.auto_repeat
        fail = struct.pack("<IIB", 75, 100, 1)
        w.auto(cli.SMSG_CAST_FAILED, fail)
        repeat.start_rotation(w.play, 75, DUMMY)
        for spell in (5019, 3044):
            w.auto(cli.SMSG_CAST_FAILED, struct.pack("<IIB", spell, 50, 1))
        self.assertIsNone(repeat.failure_for(DUMMY))
        repeat.forced_stop(w)
        w.auto(cli.SMSG_CAST_FAILED, fail)
        w.send_packet.assert_not_called()

    def test_wand_failure_and_world_change_release_rotation_ownership(self):
        w = self.world
        w.play.auto_repeat.start_rotation(w.play, 5019, DUMMY)
        w.auto(cli.SMSG_CAST_FAILED, struct.pack("<IIB", 5019, 100, 1))
        self.assertEqual(w.play.auto_repeat.failure_for(DUMMY), 100)
        w.auto(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 10, 1, 20, 50, 0))
        self.assertIsNone(w.play.auto_repeat.failure_for(DUMMY))
        self.assertFalse(w.play.auto_shot)

    def test_malformed_cancel_and_options(self):
        for wire in (CANCEL[:-1], CANCEL + b"!", b"\x00"):
            with self.subTest(wire=wire), self.assertRaises((ValueError, IndexError, struct.error)):
                auto_repeat.decode_cancel(cli.ByteReader(wire))
        for line in ("auto-repeat-stop @target", "auto-repeat-stop 75", "auto-repeat-state @self wait=nan",
                     "auto-repeat-state wait=0", "auto-repeat-state 2 3", "auto-repeat-state bad=3"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.run_line(line)
        self.world.send_packet.assert_not_called()
