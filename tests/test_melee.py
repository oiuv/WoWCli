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
