import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, call

from wowcli.gameplay import pvp_record


class PvpRecordTests(unittest.TestCase):
    def setUp(self):
        self.record = pvp_record.PvpRecord()
        self.world = SimpleNamespace(emit=Mock(), send_packet=Mock(), play=SimpleNamespace(_wait=Mock()))
        self.ratings = b"".join(struct.pack("<8I", 0, 10, 15, 900 + i, 3, 930, 5, 950) for i in range(4))
        self.rewards = struct.pack("<10I", 2200, 30, 70, 30, 400, 1800, 180, 2200, 100, 1800)

    def query(self, *replies, rules=False):
        def wait(condition, timeout):
            for opcode, body in replies:
                self.record.receive(opcode, body)
            return condition()

        self.world.play._wait.side_effect = wait
        self.record.execute(self.world, ["rules"] if rules else [])
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_fresh_replies_in_any_order(self):
        row = self.query((0x08AA, self.rewards), (0x0EBA, self.ratings))
        self.assertEqual(self.world.send_packet.call_args_list, [call(0x0826, b""), call(0x0375, b"")])
        self.assertEqual(row["status"], "received")
        data = row["brackets"]
        self.assertEqual(data["arena_2v2"]["week"], {"wins": 3, "games": 5, "best_rating": 930})
        self.assertEqual(data["arena_3v3"]["season"], {"wins": 10, "games": 15, "best_rating": 950})
        self.assertEqual(data["arena_5v5"]["rating"], 902)
        self.assertEqual(data["rated_battleground"]["rating"], 903)
        week = row["weekly_conquest"]
        self.assertEqual(week["remaining"], 2100)
        self.assertEqual(week["arena_or_random_bg"], {"earned": 30, "cap": 1800})
        self.assertEqual(week["rated_battleground"], {"earned": 70, "cap": 2200})
        self.assertEqual(week["win_reward"], {"arena": 180, "rated_battleground": 400})

    def test_no_stale_data_when_missing_a_reply(self):
        self.record.receive(pvp_record.RATINGS, self.ratings)
        row = self.query((pvp_record.REWARDS, self.rewards))
        self.assertEqual(row["status"], "partial")
        self.assertIsNone(row["brackets"])
        self.assertEqual(self.query(), {"status": "unconfirmed", "season": None, "brackets": None,
                                        "weekly_conquest": None})

    def test_each_pool_is_limited_by_the_shared_capacity(self):
        data = struct.pack("<10I", 2200, 1790, 390, 1790, 400, 1800, 180, 2200, 2180, 1800)
        week = pvp_record.decode_rewards(data)
        self.assertEqual(week["remaining_by_source"], {"arena_or_random_bg": 10, "rated_battleground": 20})
        over = struct.pack("<10I", 2200, 1800, 450, 1800, 400, 1800, 180, 2200, 2250, 1800)
        self.assertEqual(set(pvp_record.decode_rewards(over)["remaining_by_source"].values()), {0})

    def test_season_is_passive_and_rules_are_opt_in_and_fresh(self):
        self.record.receive(0x069B, struct.pack("<II", 14, 15))
        self.assertEqual(self.query()["status"], "unconfirmed")
        self.world.send_packet.reset_mock()
        constants = struct.pack("<IffIf", 2000, 1639.28, 0.00412, 3500, 1511.26)
        row = self.query((0x080A, b"\x98"), (0x0EAB, constants), (0x08AA, self.rewards),
                         (0x0EBA, self.ratings), rules=True)
        self.assertEqual(self.world.send_packet.call_args_list,
                         [call(op, b"") for op in (0x0826, 0x0375, 0x0A22, 0x0365)])
        self.assertEqual(row["season"], {"current": 15, "previous": 14})
        self.assertEqual(row["status"], "received")
        self.assertEqual(row["rules"]["option_bits"], [True, False, False, True, True])
        formula = row["rules"]["conquest_formula"]
        self.assertEqual((formula["minimum_per_week"], formula["maximum_per_week"]), (2000, 3500))
        self.assertAlmostEqual(formula["numerator"], 0.00412)
        self.assertEqual(row["weekly_conquest"]["cap"], 2200)
        partial = self.query((0x08AA, self.rewards), (0x0EBA, self.ratings), rules=True)
        self.assertEqual(partial["status"], "partial")
        self.assertEqual(partial["rules"], {"option_bits": None, "conquest_formula": None})
        self.assertNotIn("rules", self.query())
        self.assertEqual(self.query()["season"]["current"], 15)

    def test_unrelated_packets_cannot_complete_a_record(self):
        data = struct.pack("<IffIf", 0, 2.3, 0.1, 20, 3.4)
        row = self.query((pvp_record.OPTIONS, b"\xf8"), (pvp_record.FORMULA, data))
        self.assertEqual(row["status"], "unconfirmed")
        with self.assertRaises(ValueError):
            self.record.receive(pvp_record.FORMULA, struct.pack("<IffIf", 0, float("nan"), 1, 2, 3))

    def test_bad_reply_is_not_recorded_and_argument_errors_do_not_send(self):
        for opcode in pvp_record.DECODERS:
            with self.assertRaises((ValueError, struct.error)):
                self.record.receive(opcode, b"")
        self.assertFalse(self.record.replies)
        with self.assertRaises(ValueError):
            self.record.execute(self.world, ["extra"])
        self.world.send_packet.assert_not_called()
