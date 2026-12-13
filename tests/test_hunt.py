import json
import unittest
from unittest.mock import Mock, patch

from wowcli import cli


class AutomaticKillTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.emit, self.world.attack_stop = Mock(), Mock()
        self.world.send_packet = Mock()
        self.world.move_stop = Mock()
        self.world.map_id, self.world.pos = 1, (12., 32., 7.)
        self.play = self.world.play
        self.play.is_dead = Mock(return_value=False)
        self.play._ensure_hunter_pet = Mock()
        self.play.fight = Mock(return_value="dead")
        self.play.loot_unit = Mock()
        self.play.attackers = Mock(return_value=[])
        self.play.quest_log = Mock(return_value={})
        self.first = self.unit(7, 3098)
        self.second = self.unit(9, 3098)
        self.play.nearest = Mock(side_effect=[self.first, self.second])

    def unit(self, guid, entry):
        unit = self.play.objs[guid] = cli.TrackedObject(guid, 3)
        unit.fields.update({cli.UF_ENTRY: entry, cli.UF_UNIT_HEALTH: 110})
        unit.pos = (12., 31., 7.)
        return unit

    def run_kill(self, args, stopped=False):
        self.world.emit.reset_mock()
        if stopped:
            with self.assertRaises(cli.session.GameplayStopped):
                cli.run_verb(self.world, None, "kill 3098 " + args, strict=True)
        else:
            cli.run_verb(self.world, None, "kill 3098 " + args, strict=True)
        results = [json.loads(call.kwargs["data"]) for call in self.world.emit.call_args_list
                   if call.args == ("kill_result",)]
        self.assertEqual(len(results), 1)
        self.assertIsNone(self.world._action_deadline)
        return results[0]

    def test_reports_matching_deaths_and_only_the_final_fresh_killer(self):
        log = self.world.combat_log
        log.record(self.world, 23, 9, {"type": "kill"})

        def fight(verb, args, guid, *rest, **kwargs):
            if guid == 7:
                log.record(self.world, 33, 7, {"type": "kill"})
                log.record(self.world, 34, 9, {"type": "kill"})
            return "dead"

        self.play.fight.side_effect = fight
        row = self.run_kill("count=2 loot=1")
        self.assertEqual((row["status"], row["reason"], row["kills"], row["count"]), ("goal_met", "count", 2, 2))
        self.assertEqual((row["last_target_guid"], row["killer_guid"], row["confirmed_deaths"]), ("9", None, 2))
        self.assertEqual(self.play.loot_unit.call_count, 2)

    def test_quest_credit_after_yield_does_not_prove_death(self):
        self.play.quest_status = Mock(return_value="incomplete")
        self.play._quest_count_sum = Mock(side_effect=[0, 1, 1])
        self.play.quest_state_str = Mock(return_value="incomplete")

        def yield_credit(*args, **kwargs):
            self.play.quest_credit[(71, 3098)] = (6, 6)
            return "yielded"

        self.play.fight.side_effect = yield_credit
        r = self.run_kill("quest=71")
        self.assertEqual((r["reason"], r["last_outcome"], r["count"]), ("quest_credit", "yielded", None))
        self.assertEqual((r["kills"], r["confirmed_deaths"], r["quest_only_credits"]), (1, 0, 1))
        self.assertEqual(r["quest_credit"], {"count": 6, "required": 6})
        self.assertIsNone(r["killer_guid"])

    def test_defending_against_another_entry_does_not_count(self):
        attacker = self.unit(12, 3102)
        self.play.attackers.side_effect = [[attacker], [attacker], [], []]
        self.play.pick_attacker = Mock(return_value=attacker)
        self.play.too_strong = Mock(return_value=False)
        r = self.run_kill("")
        self.assertEqual(self.play.fight.call_count, 2)
        self.assertEqual((r["last_target_guid"], r["kills"], r["confirmed_deaths"]), ("7", 1, 1))

    def test_met_condition_leaves_seat_and_pet_alone(self):
        self.play.vehicle, self.play.vehicle_guid = True, 12
        r = self.run_kill("until=map:1 count=2")
        self.assertEqual((r["reason"], r["kills"], r["last_target_guid"]), ("condition", 0, None))
        self.world.send_packet.assert_not_called()
        self.play._ensure_hunter_pet.assert_not_called()

    def test_optional_timeout_keeps_partial_progress_and_resets_tactics(self):
        self.play.fight.side_effect = ["dead", cli.session.ActionDeadlineExceeded]
        r = self.run_kill("count=2 optional=1 brave=1 nopet=1")
        self.assertEqual((r["status"], r["kills"], r["last_target_guid"]), ("timed_out", 1, "7"))
        self.assertTrue(r["optional"])
        self.assertFalse(self.play.brave or self.play.no_pet_attack)

    def test_stop_during_loot_records_the_prior_kill(self):
        self.play.loot_unit.side_effect = cli.session.GameplayStopped("kill", "no-loot", 1, self.world.pos)
        r = self.run_kill("count=2 loot=1", stopped=True)
        self.assertEqual((r["reason"], r["status"], r["kills"]), ("no-loot", "stopped", 1))

    def test_invalid_requests_never_start_combat(self):
        for args in ("count=0", "quest=-1", "count=1 count=2", "2"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.run_kill(args)
        self.play.fight.assert_not_called()
