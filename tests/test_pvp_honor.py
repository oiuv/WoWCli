import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import currencies, pvp_honor


CREDIT = struct.pack("<IIB", 0, 170, 0)


class HonorTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.emit = Mock()
        self.world.char_guid = 55
        self.me = cli.TrackedObject(55, 4)
        self.world.play.objs[55] = self.me

    def event(self, name):
        self.assertEqual(self.world.emit.call_args.args, (name,))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def query(self, args=""):
        cli.run_verb(self.world, None, "pvp-honor " + args, strict=True)
        return self.event("pvp_honor")

    def test_award_does_not_infer_a_kill_or_modify_the_wallet(self):
        self.world.auto(0x100A, CREDIT)
        event = self.event("pvp_credit")
        self.assertEqual(event, {"honor_raw": 170, "honor": 1.7, "victim_rank": 0,
                                 "victim_guid": None, "sequence": 1})
        row = self.query()
        self.assertIsNone(row["balance"])
        self.assertEqual(row["honorable_kills"]["today"], 0)
        self.me.fields.update({cli.UF_UNIT_END + 0x6C1: (11 << 16) | 7, cli.UF_UNIT_END + 0x6C2: 65000})
        self.world.currency_wallet.currencies[392] = currencies.Currency(11)
        row = self.query()
        self.assertEqual(row["honorable_kills"], {"today": 7, "yesterday": 11, "lifetime": 65000})
        self.assertEqual((row["balance"], row["session_awarded"], row["recent"]), (11, 1.7, [event]))

    def test_ranked_victim_guid_in_wire_order(self):
        packet = struct.pack("<IIB", 19, 24, 0xff) + bytes.fromhex("06 09 07 00 03 05 04 02")
        self.world.auto(pvp_honor.CREDIT, packet)
        row = self.event("pvp_credit")
        self.assertEqual(row, {"honor_raw": 24, "honor": 0.24, "victim_rank": 19,
                               "victim_guid": str(0x0807060504030201), "sequence": 1})

    def test_bounded_window_and_relog(self):
        for _ in range(52):
            self.world.auto(pvp_honor.CREDIT, CREDIT)
        row = self.query("limit=50")
        self.assertEqual((row["session_credits"], row["session_awarded_raw"]), (52, 52 * 170))
        self.assertEqual(row["session_awarded"], 88.4)
        self.assertEqual([e["sequence"] for e in row["recent"]], list(range(3, 53)))
        self.assertEqual(len(self.query()["recent"]), 10)
        self.assertEqual(self.query("limit=0")["recent"], [])
        self.world.auto(cli.SMSG_LOGOUT_COMPLETE, b"")
        self.assertEqual(self.world.honor.count, 0)
        self.assertFalse(self.world.honor.history)
        with self.assertRaises(ValueError):
            self.query()

    def test_bad_packets_and_bad_limits(self):
        with patch("wowcli.cli.log"):
            for bad in (CREDIT[:7], CREDIT[:-1], CREDIT + b"x", CREDIT[:-1] + b"\xff"):
                self.world.auto(pvp_honor.CREDIT, bad)
        self.assertEqual(self.query()["session_credits"], 0)
        for args in ("1", "limit=51", "limit=-1", "limit=x", "limit=0 extra"):
            with self.assertRaises(ValueError):
                self.query(args)
