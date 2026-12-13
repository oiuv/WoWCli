import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli


class FocusedCombatTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.emit = Mock()
        self.world.attack_stop = Mock()
        self.world.map_id = 724
        self.world.pos = (3130., 530., 73.)
        self.play = self.world.play
        self.play.is_dead = Mock(return_value=False)
        self.play._ensure_hunter_pet = Mock()
        self.play.fight = Mock(return_value="dead")
        self.play.loot_unit = Mock()
        self.play.nearest = Mock(side_effect=AssertionError("unexpected replacement target"))
        self.play.attackers = Mock(side_effect=AssertionError("unexpected target switch"))
        self.target(31)
        self.target(32)
        self.guid = 17379564551715946504
        self.unit = self.target(self.guid)

    def target(self, guid):
        unit = SimpleNamespace(kind="unit", entry=40417, guid=guid, alive=lambda: True,
                               position=lambda: (3133., 533., 73.), max_health=600,
                               attackable=lambda: True, tapped_by_other=lambda: False)
        self.play.objs[guid] = unit
        return unit

    def run_command(self, suffix):
        cli.run_verb(self.world, None, "kill 40417 guid=" + suffix, strict=True)
        event = self.world.emit.call_args
        self.assertEqual(event.args, ("kill_result",))
        return json.loads(event.kwargs["data"])

    def test_only_fights_and_loots_the_selected_unit(self):
        r = self.run_command(hex(self.guid) + " loot=1 count=1")
        self.assertEqual(r, {"entry": 40417, "guid": str(self.guid), "status": "dead",
                             "kills": 1, "killer_guid": None})
        self.assertEqual(self.play.fight.call_args.args[2], self.guid)
        self.assertEqual(self.play.loot_unit.call_args.args[2], self.guid)
        self.world.attack_stop.assert_called_once()

    def test_only_new_kill_events_for_the_selected_guid_identify_the_killer(self):
        log = self.world.combat_log
        log.record(self.world, 88, self.guid, {"type": "kill"})
        self.assertIsNone(self.run_command(str(self.guid))["killer_guid"])

        def teammate(*args, **kwargs):
            log.record(self.world, 89, self.guid, {"type": "kill"})
            log.record(self.world, 90, 31, {"type": "kill"})
            log.record(self.world, 91, self.guid, {"type": "damage"})
            return "dead"

        self.play.fight.side_effect = teammate
        self.assertEqual(self.run_command(str(self.guid))["killer_guid"], "89")

    def test_unavailable_targets_do_not_move_summon_a_pet_or_fall_back(self):
        for field, value, expected in (
                ("entry", 40419, "target_mismatch"), ("kind", "player", "target_mismatch"),
                ("alive", lambda: False, "already_dead"), ("position", lambda: None, "position_unknown"),
                ("attackable", lambda: False, "not_attackable"), ("tapped_by_other", lambda: True, "tapped")):
            with self.subTest(field=field), patch.object(self.unit, field, value):
                self.assertEqual(self.run_command(str(self.guid))["status"], expected)
        self.assertEqual(self.run_command("9999")["status"], "gone")
        self.play.is_dead.return_value = True
        self.assertEqual(self.run_command("31")["status"], "died")
        self.play._ensure_hunter_pet.assert_not_called()
        self.play.fight.assert_not_called()
        self.world.attack_stop.assert_not_called()

    def test_a_teammate_can_finish_the_target_while_the_pet_is_called(self):
        self.play._ensure_hunter_pet.side_effect = lambda _: setattr(self.unit, "alive", lambda: False)
        r = self.run_command(str(self.guid) + " loot=1")
        self.assertEqual((r["status"], r["kills"]), ("already_dead", 0))
        self.play.fight.assert_not_called()
        self.play.loot_unit.assert_not_called()

    def test_object_replacement_during_approach_aborts_the_fight(self):
        def swap(*args, abort_fn):
            self.assertFalse(abort_fn())
            self.target(self.guid)
            self.assertTrue(abort_fn())
            return "abort"

        self.play.fight.side_effect = swap
        self.assertEqual(self.run_command(str(self.guid))["status"], "gone")
        self.play.fight.assert_called_once()
        self.world.attack_stop.assert_called_once()

    def test_immediate_despawn_is_counted_only_with_a_fresh_kill(self):
        def vanish(*args, abort_fn):
            self.world.combat_log.record(self.world, 83, self.guid, {"type": "kill"})
            del self.play.objs[self.guid]
            self.assertTrue(abort_fn())
            return "abort"

        self.play.fight.side_effect = vanish
        r = self.run_command(str(self.guid) + " loot=1")
        self.assertEqual((r["status"], r["kills"], r["killer_guid"]), ("dead", 1, "83"))
        self.play.loot_unit.assert_not_called()
        retry = self.run_command(str(self.guid))
        self.assertEqual((retry["status"], retry["kills"], retry["killer_guid"]), ("gone", 0, None))

    def test_old_kill_damage_and_another_kill_do_not_prove_death(self):
        def vanish(*args, **kwargs):
            self.world.combat_log.record(self.world, 8, self.guid, {"type": "damage"})
            self.world.combat_log.record(self.world, 8, 31, {"type": "kill"})
            del self.play.objs[self.guid]
            return "abort"

        self.world.combat_log.record(self.world, 8, self.guid, {"type": "kill"})
        self.play.fight.side_effect = vanish
        r = self.run_command(str(self.guid))
        self.assertEqual((r["status"], r["kills"], r["killer_guid"]), ("gone", 0, None))

    def test_map_transfer_and_replacement_still_abort(self):
        def change_map(*args, **kwargs):
            self.world.combat_log.record(self.world, 83, self.guid, {"type": "kill"})
            del self.play.objs[self.guid]
            self.world.map_id = 1
            return "abort"

        self.play.fight.side_effect = change_map
        self.assertEqual(self.run_command(str(self.guid))["status"], "gone")

    def test_automatic_selection_finishes_without_looting_a_vanished_target(self):
        def vanish(*args, **kwargs):
            del self.play.objs[self.guid]
            self.world.combat_log.record(self.world, 83, self.guid, {"type": "kill"})
            return "gone"

        self.unit.short = lambda: "summon"
        self.play.fight.side_effect = vanish
        self.play.attackers = Mock(return_value=[])
        self.play.nearest = Mock(side_effect=[self.unit])
        kills = self.play.kill_loop("kill", [], 40417, lambda n: n >= 1, True, 3, 3, rest_limit=0)
        self.assertEqual(kills, 1)
        self.play.nearest.assert_called_once()
        self.play.loot_unit.assert_not_called()

    def test_timeout_identifies_the_unit_and_restores_the_action_budget(self):
        self.play.fight.side_effect = cli._ActionDeadlineExceeded
        self.play.stuck = Mock(side_effect=SystemExit(3))
        with self.assertRaises(SystemExit):
            self.run_command("31 timeout=2")
        events = {call.args[0]: json.loads(call.kwargs["data"]) for call in self.world.emit.call_args_list}
        self.assertEqual(events["kill_result"]["status"], "timed_out")
        self.assertEqual(events["combat_timeout"]["guid"], "31")
        self.assertIsNone(self.world._action_deadline)
        self.world.attack_stop.assert_called_once()

    def test_invalid_guid_or_multi_target_requests_are_rejected(self):
        for arg in ("guid=1", "40417 guid=31 guid=32", "40417 guid=31 count=2", "40417 guid=0",
                    "40417 guid=-1", "40417 guid=bad", "40417 guid=18446744073709551616", "40417 12 guid=31"):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                cli.run_verb(self.world, None, "kill " + arg, strict=True)
        self.play.fight.assert_not_called()
