import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import threat_packets as packets


# Two players and a Stormwind Training Dummy on an isolated 18414 realm.
DUMMY = 17379524724484399282
ONE, TWO = 504403158265495553, 504403158265495554
OPEN = bytes.fromhex("58e800004a30a900000000030678e1b303f0030631")
PAIR = bytes.fromhex("ee00002030380600790000000603d9000000e1a9037831b3f0")
SWITCH = bytes.fromhex("58e800008a0a30a954010000000645010000030678e1b303f0000631")
REMOVE = bytes.fromhex("ef240378a9f0b3e1310603")
CLEAR = bytes.fromhex("fef0b3a903e13178")


class ThreatTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid, w.char_name = ONE, "Warrior"
        w.play.objs = {g: cli.TrackedObject(g, 4 if g != DUMMY else 3) for g in (ONE, TWO, DUMMY)}
        w.play.me().fields.update({cli.UF_UNIT_TARGET: DUMMY & 0xFFFFFFFF, cli.UF_UNIT_TARGET + 1: DUMMY >> 32})
        w.unit_focus_guid = DUMMY
        w.emit, w.send_packet = Mock(), Mock()
        w.social.names[TWO] = "Paladin"

    def read(self, line="threat"):
        cli.run_verb(self.world, None, line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_victim_change_members_and_clear(self):
        w = self.world
        self.assertEqual(self.read()["status"], "no_threat_observed")
        w.auto(packets.HIGHEST, OPEN)
        first = self.read("threat @target")
        self.assertEqual((first["unit_guid"], first["victim_guid"]), (str(DUMMY), str(TWO)))
        self.assertIsNone(first["members"][0]["pct_of_max"])
        w.auto(packets.UPDATE, PAIR)
        pair = self.read("threat @focus")
        self.assertEqual(pair["victim_guid"], str(TWO))
        self.assertEqual([(m["name"], m["threat"], m["self"], m["pct_of_max"]) for m in pair["members"]],
                         [("Paladin", 217, False, 100), ("Warrior", 121, True, 55.76)])
        w.auto(packets.HIGHEST, SWITCH)
        changes, = self.read("threat all")["units"]
        self.assertEqual(changes["victim_guid"], str(ONE))
        self.assertEqual([m["threat"] for m in changes["members"]], [340, 325])
        w.auto(packets.REMOVE, REMOVE)
        self.assertEqual([m["guid"] for m in self.read()["members"]], [str(ONE)])
        self.assertEqual(self.read("combat-log @focus limit=3")["guid"], str(DUMMY))
        w.auto(packets.CLEAR, CLEAR)
        self.assertEqual(self.read()["status"], "cleared")
        self.assertFalse(self.read("threat all")["units"])
        self.assertFalse(w.play.errors)
        w.send_packet.assert_not_called()

    def test_keep_unknown_victim_distinct_from_the_highest_numeric_value(self):
        w = self.world
        w.auto(packets.UPDATE, PAIR)
        self.assertIsNone(self.read()["victim_guid"])
        w.auto(packets.HIGHEST, SWITCH)
        w.auto(packets.UPDATE, PAIR)
        self.assertEqual(self.read()["victim_guid"], str(ONE))
        w.auto(packets.HIGHEST, OPEN)
        w.auto(packets.REMOVE, REMOVE)
        self.assertIsNone(self.read()["victim_guid"])

    def test_pull_margin_uses_the_announced_victim_and_observed_range(self):
        w = self.world
        w.play.objs[DUMMY].pos = (0.0, 0.0, 0.0)
        reach = struct.unpack("<I", struct.pack("<f", 1.5))[0]
        for obj in (w.play.objs[DUMMY], w.play.me()):
            obj.fields[cli.UF_UNIT_COMBAT_REACH] = reach
        w.auto(packets.HIGHEST, OPEN)
        w.auto(packets.UPDATE, PAIR)

        for yards, estimate, threshold, margin in ((2.0, "melee", 110, 118),
                                                  (6.0, "movement_dependent", None, None),
                                                  (12.0, "ranged", 130, 162)):
            with self.subTest(estimate=estimate):
                w.pos = (yards, 0.0, 0.0)
                result = self.read()
                victim, self_row = result["members"]
                self.assertEqual(result["victim_threat"], 217)
                self.assertIsNone(victim["pull_margin"])
                self.assertEqual(self_row["pct_of_victim"], 55.76)
                self.assertEqual(self_row["pull_margin"], {
                    "range_estimate": estimate, "distance_yards": yards, "base_melee_range_yards": 5.0,
                    "threshold_pct_of_victim": threshold, "additional_threat": margin,
                    "additional_threat_by_range": {"melee": 118, "ranged": 162},
                })

        w.play.objs[DUMMY].pos = None
        self.assertEqual(self.read()["members"][1]["pull_margin"]["range_estimate"], "unknown")
        w.send_packet.assert_not_called()

    def test_wait_on_new_information_and_drop_stale_tables(self):
        w = self.world
        w.play._wait = Mock(return_value=False)
        w.auto(packets.HIGHEST, OPEN)
        self.assertEqual(self.read("threat wait=1")["status"], "timed_out")
        w.play._wait.side_effect = lambda *a, **kw: w.auto(packets.HIGHEST, SWITCH)
        self.assertEqual(self.read("threat @target wait=1")["victim_guid"], str(ONE))
        w.play._wait.side_effect = lambda *a, **kw: w.play._forget(DUMMY)
        self.assertEqual(self.read("threat wait=2")["status"], "left_view")
        w.auto(packets.UPDATE, PAIR)
        self.assertFalse(w.play.threat.tables)
        w.play.objs[DUMMY] = cli.TrackedObject(DUMMY, 3)
        w.auto(packets.UPDATE, PAIR)
        w.auto(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 4, 1, 0, 0, 0))
        self.assertFalse(w.play.threat.tables)

    def test_reject_incomplete_data_and_invalid_requests(self):
        for op, body in ((packets.HIGHEST, SWITCH), (packets.UPDATE, PAIR),
                         (packets.REMOVE, REMOVE), (packets.CLEAR, CLEAR)):
            for malformed in (body[:-1], body + b"!", b"\xff" * 11):
                with self.subTest(op=op, malformed=malformed), self.assertRaises((ValueError, IndexError, struct.error)):
                    packets.decode(op, cli.ByteReader(malformed))
        self.world.play.me().fields.clear()
        self.assertEqual(self.read()["status"], "no_target")
        for line in ("threat @self", "threat all wait=2", "threat wait=nan", "threat wait=0", "threat 2 3",
                     "threat wait=2 wait=2", "threat bogus", "threat 1234"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                self.read(line)
