import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader
from wowcli.gameplay import cast_control


PLAYER = 0x0700000000000201
HEARTHSTONE = 8690
FISHING = 131476
CAST_FAILURE = bytes.fromhex("8a06000300f221000001")
FISHING_FAILURE = bytes.fromhex("8a060003009401020001")
DELAY = bytes.fromhex("52030600f4010000")
CHANNEL_START = bytes.fromhex("91000603006842000094010200")
CHANNEL_END = bytes.fromhex("9106030000000000")


class CastControlTests(unittest.TestCase):
    def setUp(self):
        self.control = cast_control.CastControl()
        self.world = SimpleNamespace(char_guid=PLAYER, emit=Mock(), send_packet=Mock(),
                                     play=SimpleNamespace(_wait=Mock()))
        clock = patch.object(cast_control.time, "monotonic", return_value=100.0)
        self.clock = clock.start()
        self.addCleanup(clock.stop)

    def command(self, name, *args):
        self.control.execute(self.world, name, args)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def receive(self, opcode, body):
        self.control.receive(self.world, opcode, ByteReader(body))

    def begin_cast(self):
        self.control.observe_start({"spell_id": HEARTHSTONE, "cast_sequence": 1,
                                    "cast_time_ms": 10000, "flags": 0})

    def test_stop_cast_waits_for_own_matching_failure(self):
        self.begin_cast()
        self.receive(cast_control.SPELL_DELAYED, DELAY)
        view = self.command("cast-state")
        self.assertEqual((view["remaining_ms"], view["pushback_ms"]), (10500, 500))

        def wait(until, timeout):
            self.receive(cast_control.SPELL_FAILURE, CAST_FAILURE[:-1] + bytes([2]))
            self.assertFalse(until())
            self.receive(cast_control.SPELL_FAILURE, CAST_FAILURE)
            self.assertTrue(until())

        self.world.play._wait.side_effect = wait
        self.assertEqual(self.command("cast-stop", str(HEARTHSTONE))["status"], "interrupted")
        self.world.send_packet.assert_called_once_with(cast_control.CANCEL_CAST, bytes.fromhex("00f221000001"))
        self.assertEqual(self.command("cast-state")["status"], "idle")

    def test_channel_requires_own_end_and_interrupt_packets(self):
        self.receive(cast_control.CHANNEL_START, CHANNEL_START)
        self.assertEqual(self.command("cast-state")["status"], "channeling")

        def wait(until, timeout):
            self.receive(cast_control.SPELL_FAILURE, FISHING_FAILURE)
            self.assertFalse(until())
            self.receive(cast_control.CHANNEL_UPDATE, CHANNEL_END)
            self.assertFalse(until())
            self.receive(cast_control.SPELL_FAILURE, FISHING_FAILURE)
            self.assertTrue(until())

        self.world.play._wait.side_effect = wait
        self.assertEqual(self.command("cast-stop")["status"], "interrupted")
        self.world.send_packet.assert_called_once_with(cast_control.CANCEL_CAST, bytes.fromhex("8094010200"))
        self.assertEqual(self.command("cast-state")["status"], "idle")

    def test_matching_failure_marks_a_confirmed_channel_interrupted_without_a_stop_request(self):
        self.world.casts = SimpleNamespace(pending=(FISHING, 1), result={
            "status": "executed", "spell_id": FISHING, "cast_sequence": 1,
        })
        self.receive(cast_control.CHANNEL_START, CHANNEL_START)
        active = self.control.active
        self.receive(cast_control.CHANNEL_UPDATE, CHANNEL_END)
        self.receive(cast_control.SPELL_FAILURE, FISHING_FAILURE[:-1] + bytes([2]))
        self.assertEqual(active.outcome, "ended")
        self.receive(cast_control.SPELL_FAILURE, FISHING_FAILURE)
        self.assertEqual(active.outcome, "interrupted")

    def test_natural_channel_end_is_not_reported_as_an_interrupt(self):
        self.receive(cast_control.CHANNEL_START, CHANNEL_START)
        self.world.play._wait.side_effect = lambda until, timeout: self.receive(cast_control.CHANNEL_UPDATE, CHANNEL_END)
        self.assertEqual(self.command("cast-stop")["status"], "ended")

    def test_matching_success_completes_a_cast_while_other_units_are_ignored(self):
        self.begin_cast()
        reply = {"spell_id": HEARTHSTONE, "cast_sequence": 1, "caster_guid": str(PLAYER)}
        self.assertFalse(self.control.observe_success(PLAYER, dict(reply, caster_guid=str(PLAYER + 1))))
        self.assertFalse(self.control.observe_success(PLAYER, dict(reply, cast_sequence=2)))
        self.assertEqual(self.command("cast-state")["status"], "casting")
        self.receive(cast_control.SPELL_DELAYED, DELAY)
        self.receive(cast_control.SPELL_DELAYED, DELAY)
        self.assertTrue(self.control.observe_success(PLAYER, reply))
        self.assertEqual(reply["cast_time_ms"], 10_000)
        self.assertEqual(reply["pushback_ms"], 1000)
        self.assertFalse(self.control.observe_success(PLAYER, reply))
        self.assertEqual(self.command("cast-state")["status"], "idle")

    def test_stop_does_not_send_for_a_different_spell_or_an_inactive_timer(self):
        self.assertEqual(self.command("cast-stop")["status"], "idle")
        self.begin_cast()
        self.assertEqual(self.command("cast-stop", str(FISHING))["status"], "different_spell")
        self.clock.return_value += 11
        self.assertEqual(self.command("cast-stop")["status"], "awaiting_update")
        self.world.send_packet.assert_not_called()
