import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import combat_log, melee


# Three attack starts and two stops observed together at a Stormwind dummy.
DUMMY = 17379524724484399282
ONE, TWO = 504403158265495553, 504403158265495554
FIRST = bytes.fromhex("c6ab78b3a93100f00306e1")
BACK = bytes.fromhex("c9d5007831e1b306a9f003")
SECOND = bytes.fromhex("c6ab78b3a93103f00306e1")
STOP_ONE = bytes.fromhex("c93980b3780300a93106e1f0")
STOP_TWO = bytes.fromhex("c93980b3780303a93106e1f0")


class MeleeTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid, w.char_name = ONE, "Warrior"
        w.play.objs = {g: cli.TrackedObject(g, 4 if g != DUMMY else 3) for g in (ONE, TWO, DUMMY)}
        w.unit_focus_guid = DUMMY
        w.emit, w.send_packet = Mock(), Mock()
        w.social.names[TWO] = "Paladin"

    def read(self, args=""):
        cli.run_verb(self.world, None, "attack-state " + args, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("attack_state",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_observe_both_directions_without_using_selection(self):
        w = self.world
        self.assertEqual(self.read()["status"], "unobserved")
        w.auto(melee.ATTACK_START, FIRST)
        self.assertEqual(self.read("@self")["target_guid"], str(DUMMY))
        self.assertEqual(self.read("@focus")["attacker_guids"], [str(ONE)])
        self.assertEqual(self.read("@focus")["status"], "unobserved")
        w.auto(melee.ATTACK_START, BACK)
        w.auto(melee.ATTACK_START, SECOND)
        w.auto(melee.ATTACK_START, SECOND)
        self.assertEqual(self.read("Paladin")["target_guid"], str(DUMMY))
        dummy = self.read(str(DUMMY))
        self.assertEqual(dummy["target_guid"], str(ONE))
        self.assertEqual(dummy["attacker_guids"], [str(ONE), str(TWO)])
        w.auto(combat_log.ATTACK_STOP, STOP_TWO)
        self.assertFalse(w.attackstop_t)
        self.assertEqual(self.read("@focus")["attacker_guids"], [str(ONE)])
        w.auto(combat_log.ATTACK_STOP, STOP_ONE)
        self.assertGreater(w.attackstop_t, 0)
        self.assertEqual(self.read(), {"status": "stopped", "unit_guid": str(ONE),
                         "target_guid": None, "stopped_target_guid": str(DUMMY),
                         "target_dead": False, "attacker_guids": [str(DUMMY)]})
        self.assertFalse(w.play.errors)
        w.send_packet.assert_not_called()

    def test_personal_stop_at_character_selection_has_no_recipient(self):
        w = self.world
        w.char_guid = None
        w.auto(melee.CANCEL_COMBAT, b"")
        self.assertFalse(w.play.errors)
        self.assertIsNone(w.play.melee.last_cancel)
        w.emit.assert_not_called()
        w.char_guid = TWO
        self.assertNotIn("last_cancel_age_ms", self.read())
        w.auto(melee.CANCEL_COMBAT, b"")
        self.assertIn("last_cancel_age_ms", self.read())

    def test_empty_personal_cancellation_keeps_incoming_and_other_players(self):
        w = self.world
        for body in (FIRST, BACK, SECOND):
            w.auto(melee.ATTACK_START, body)
        w.play._wait = Mock(side_effect=lambda *a, **kw: w.auto(0x0E8B, b""))
        with patch.object(w.reading, "receive") as read_reply:
            result = self.read("wait=1")
        read_reply.assert_not_called()
        self.assertEqual((result["status"], result["attacker_guids"]), ("stopped", [str(DUMMY)]))
        self.assertGreaterEqual(result["last_cancel_age_ms"], 0)
        self.assertIsNone(result["stopped_target_guid"])
        self.assertIsNone(result["target_dead"])
        self.assertEqual(self.read("@focus")["attacker_guids"], [str(TWO)])
        self.assertNotIn("last_cancel_age_ms", self.read("Paladin"))
        self.assertNotIn(ONE, w.play.auto_repeat.latest)
        w.play.melee.reset()
        self.assertNotIn("last_cancel_age_ms", self.read())

    def test_cancellation_does_not_overwrite_an_explicit_stop_or_accept_trailing_data(self):
        w = self.world
        w.auto(melee.ATTACK_START, FIRST)
        with self.assertRaises(ValueError):
            w.play.melee.receive(w, melee.CANCEL_COMBAT, cli.ByteReader(b"!"))
        self.assertEqual(self.read()["status"], "attacking")
        w.auto(combat_log.ATTACK_STOP, STOP_ONE)
        w.auto(melee.CANCEL_COMBAT, b"")
        self.assertEqual(self.read()["stopped_target_guid"], str(DUMMY))
        self.assertFalse(self.read()["target_dead"])
        w.play.objs[DUMMY].fields[cli.UF_UNIT_HEALTH] = 100

        def cancel(check, *args, **kwargs):
            self.assertFalse(check())
            w.auto(melee.CANCEL_COMBAT, b"")
            return check()

        w.play._wait = cancel
        self.assertEqual(self.confirm()["status"], "cancelled")
        self.assertFalse(w.play.errors)

    def test_wait_incoming_stop_and_visibility_change(self):
        w = self.world
        w.play._wait = Mock(return_value=False)
        self.assertEqual(self.read("wait=1")["status"], "timed_out")
        w.play._wait.side_effect = lambda *a, **kw: w.auto(melee.ATTACK_START, FIRST)
        self.assertEqual(self.read("@focus wait=1")["attacker_guids"], [str(ONE)])
        w.play._wait.side_effect = lambda *a, **kw: w.auto(combat_log.ATTACK_STOP, STOP_ONE)
        self.assertEqual(self.read("wait=1")["status"], "stopped")
        w.auto(melee.ATTACK_START, FIRST)
        w.auto(melee.ATTACK_START, BACK)
        w.play._wait.side_effect = lambda *a, **kw: w.play._forget(DUMMY)
        self.assertEqual(self.read("@focus wait=2")["status"], "left_view")
        self.assertEqual(self.read()["status"], "unobserved")
        self.assertEqual(self.read()["attacker_guids"], [])
        w.auto(melee.ATTACK_START, FIRST)
        self.assertEqual(self.read()["status"], "unobserved")

    def confirm(self, args="@focus"):
        cli.run_verb(self.world, None, "attack-confirm " + args, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("attack_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_confirm_matches_only_new_own_melee_against_requested_target(self):
        w = self.world
        w.play.objs[DUMMY].fields[cli.UF_UNIT_HEALTH] = 100

        def record(actor=ONE, target=DUMMY, method="melee", amount=10):
            return w.combat_log.record(w, actor, target, {"type": "damage", "method": method, "amount": amount})

        record()

        def wait(check, seconds, step):
            self.assertEqual(seconds, 3.0)
            w.auto(melee.ATTACK_START, FIRST)
            record(TWO)
            record(target=TWO)
            record(method="spell")
            self.assertFalse(check())
            record(amount=12)
            return check()

        w.play._wait = wait
        hit = self.confirm("@focus timeout=3")
        self.assertTrue(hit["request_sent"])
        self.assertEqual(hit["status"], "hit")
        self.assertEqual(hit["swing"]["amount"], 12)
        w.play._wait = lambda check, *a, **kw: bool(record(amount=0)) and check()
        repeat = self.confirm()
        self.assertFalse(repeat["request_sent"])
        self.assertEqual(repeat["status"], "no_damage")
        self.assertEqual(w.send_packet.call_count, 1)

    def test_swing_errors_timeouts_and_stops(self):
        w = self.world
        w.play.objs[DUMMY].fields[cli.UF_UNIT_HEALTH] = 100
        for code, reason in enumerate(("NOT_IN_RANGE", "BAD_FACING", "DEAD_TARGET", "CANNOT_ATTACK")):
            def wait(check, seconds, step):
                self.assertFalse(check())
                w.auto(melee.SWING_ERROR, bytes([code << 6]))
                self.assertEqual(w.emit.call_args.args, ("attack_error",))
                return check()
            w.play._wait = wait
            result = self.confirm()
            self.assertEqual(result["status"], "swing_error")
            self.assertEqual(result["error"], {"code": code, "reason": reason})
        w.play._wait = lambda check, *a, **kw: check()
        self.assertEqual(self.confirm()["status"], "unconfirmed")
        w.play._wait = lambda check, *a, **kw: (w.auto(combat_log.ATTACK_STOP, STOP_ONE), check())[1]
        self.assertEqual(self.confirm()["status"], "stopped")
        w.play._wait = lambda check, *a, **kw: (w.play._forget(DUMMY), check())[1]
        self.assertEqual(self.confirm()["status"], "left_view")

    def test_confirm_validates_before_sending(self):
        w = self.world
        for args in ("", "@self", "@focus timeout=nan", "@focus timeout=0", "@focus bad", "1 2 3", "1234"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.confirm(args)
        self.assertEqual(self.confirm()["status"], "dead_target")
        w.send_packet.assert_not_called()
        with self.assertRaises(ValueError):
            w.play.melee.receive(w, melee.SWING_ERROR, cli.ByteReader(b"xx"))

    def test_stop_wait_matches_actor_and_live_target_and_requires_fresh_evidence(self):
        w = self.world
        w.auto(melee.ATTACK_START, FIRST)
        w.auto(melee.ATTACK_START, SECOND)

        def wait(check, seconds, step):
            self.assertEqual(seconds, 2)
            w.auto(combat_log.ATTACK_STOP, STOP_TWO)
            self.assertFalse(check())
            w.auto(combat_log.ATTACK_STOP, STOP_ONE)
            self.assertTrue(check())
            return True

        w.play._wait = wait
        cli.run_verb(w, None, "attack-stop wait=2", strict=True)
        self.assertEqual(w.emit.call_args.args, ("attack_stop_result",))
        self.assertEqual(json.loads(w.emit.call_args.kwargs["data"]), {
            "status": "stopped", "request_sent": True, "target_guid": str(DUMMY), "target_dead": False})
        w.play._wait = lambda check, *a, **kw: check()
        cli.run_verb(w, None, "attack-stop wait=.1", strict=True)
        self.assertEqual(json.loads(w.emit.call_args.kwargs["data"])["status"], "unconfirmed")

    def test_plain_stop_is_immediate_and_invalid_options_cannot_stop(self):
        w = self.world
        w.play._wait = Mock()
        for args in ("wait=0", "wait=inf", "bad=2", "1 2"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                cli.run_verb(w, None, "attack-stop " + args, strict=True)
        cli.run_verb(w, None, "attack-stop", strict=True)
        w.play._wait.assert_not_called()
        w.send_packet.assert_called_once_with(cli.CMSG_ATTACKSTOP, b"")
        self.assertEqual(w.emit.call_args.args, ("attack_stop",))

    def test_fight_loop_consumes_each_fresh_swing_error_once(self):
        w = self.world
        with patch("wowcli.gameplay.melee.time.monotonic", return_value=17):
            w.auto(melee.SWING_ERROR, b"\x00")
            self.assertEqual(w.play.melee.take_recent_error(), 0)
            self.assertIsNone(w.play.melee.take_recent_error())
            w.auto(melee.SWING_ERROR, b"\x40")
        with patch("wowcli.gameplay.melee.time.monotonic", return_value=19):
            self.assertIsNone(w.play.melee.take_recent_error())
        self.assertFalse(w.play.errors)

    def test_invalid_inputs_and_worldport(self):
        w = self.world
        for wire in (FIRST[:-1], BACK + b"!", b"\x00\x00", b"\xff" * 18):
            with self.subTest(wire=wire), self.assertRaises((ValueError, IndexError, struct.error)):
                melee.decode_start(cli.ByteReader(wire))
        for args in ("@self wait=0", "wait=nan", "wait=inf", "2 3", "wait=1 wait=2", "wrong=1", "1234"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.read(args)
        w.auto(melee.ATTACK_START, FIRST)
        w.auto(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 10, 1, 20, 50, 0))
        self.assertEqual(self.read()["status"], "unobserved")
        self.assertFalse(w.play.errors)
