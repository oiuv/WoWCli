import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import cast_on
from wowcli.session import ActionDeadlineExceeded, GameplayStopped


class CastOnTests(unittest.TestCase):
    def setUp(self):
        self.world = cli.WorldClient.__new__(cli.WorldClient)
        self.world._action_deadline = None
        self.world.on_transport = False
        self.world.pos = (0, 0, 0)
        self.world.move_face = Mock()
        self.world.set_selection = Mock()
        self.world.casts = Mock(sequence=4, result=None)
        self.world.casts.run.return_value = {"status": "executed", "cast_sequence": 4, "spell_id": 1130}
        self.near = SimpleNamespace(guid=7, entry=51, kind="unit", alive=lambda: True, position=lambda: (4, 0, 0))
        self.far = SimpleNamespace(guid=8, entry=51, kind="unit", alive=lambda: True, position=lambda: (14, 0, 0))
        self.play = Mock(used_targets={}, objs={7: self.near, 8: self.far}, vehicle=False, char_class=3)
        self.play.objects_of.return_value = [self.near, self.far]
        self.play.is_dead.return_value = False
        self.play.attackers.return_value = []
        self.play.stuck.side_effect = lambda verb, args, reason, quest: self.stop(verb, reason, quest)
        self.world.play = self.play
        emit = patch.object(cast_on, "emit_data")
        self.emit = emit.start()
        self.addCleanup(emit.stop)

    def stop(self, verb, reason, quest):
        raise GameplayStopped(verb, reason, 0, self.world.pos, quest)

    def execute(self, options=""):
        return cli.run_play_verb(self.world, None, "cast-on", ["1130", "51", *options.split()])

    def result(self):
        self.assertEqual(self.emit.call_args.args[1], "cast_on_result")
        return self.emit.call_args.args[2]

    def test_selects_exact_target_and_waits_for_confirmation(self):
        self.assertTrue(self.execute("guid=0x8 wait=2.5 fresh=1"))
        self.world.set_selection.assert_called_once_with(8)
        self.world.casts.run.assert_called_once_with(self.world, 1130, 8, 2.5)
        self.assertEqual(self.result()["guid"], "8")
        self.assertEqual(self.result()["requested_guid"], "8")
        self.assertEqual(self.result()["cast"]["cast_sequence"], 4)
        self.assertEqual(self.play.used_targets[("cast-on", 1130, 51)], {8})
        self.play.goto_object.assert_not_called()
        self.assertIsNone(self.world._action_deadline)

    def test_line_of_sight_retry_never_switches_to_the_nearer_unit(self):
        self.world.casts.run.side_effect = [
            {"status": "rejected", "reason_name": "LINE_OF_SIGHT", "reason": 50, "cast_sequence": 4},
            {"status": "executed", "cast_sequence": 5},
        ]
        self.play.goto_object.return_value = self.far
        self.execute("min=8")
        self.assertEqual([c.args[2] for c in self.world.casts.run.call_args_list], [8, 8])
        self.assertEqual(self.play.goto_object.call_args.kwargs["target_guid"], 8)
        self.assertEqual(self.play.goto_object.call_args.args[4], 10)
        self.assertEqual(len(self.result()["attempts"]), 2)
        self.assertEqual(self.result()["status"], "executed")

    def test_aura_is_checked_again_after_walking(self):
        def approach(*args, **kwargs):
            self.assertTrue(kwargs["pred"](self.far))
            return self.far

        self.play.goto_object.side_effect = approach
        with patch.object(cast_on.auras, "filter_unit", side_effect=[(True,), (False,)]):
            with self.assertRaises(GameplayStopped):
                self.execute("range=3 guid=8 aura=567")
        self.assertEqual(self.result()["status"], "target_changed")
        self.assertFalse(self.result()["sent"])
        self.world.casts.run.assert_not_called()

    def test_failed_cast_preserves_reason_and_does_not_consume_fresh_target(self):
        self.world.casts.run.return_value = {"status": "rejected", "reason_name": "BAD_TARGETS",
                                             "reason": 13, "cast_sequence": 4}
        with self.assertRaises(GameplayStopped):
            self.execute("fresh=1")
        self.assertEqual(self.result()["cast"]["reason_name"], "BAD_TARGETS")
        self.assertFalse(self.play.used_targets[("cast-on", 1130, 51)])

    def test_deadline_after_a_matched_reply_preserves_it(self):
        def last_batch(*_):
            self.world.casts.result = {"spell_id": 1130, "cast_sequence": 4, "status": "executed", "hits": ["8"]}
            raise ActionDeadlineExceeded

        self.world.casts.run.side_effect = last_batch
        self.execute("guid=8 wait=.2")
        self.assertEqual(self.result()["status"], "executed")
        self.assertEqual(self.result()["cast"]["hits"], ["8"])

    def test_unconfirmed_request_is_never_repeated(self):
        self.world.casts.run.side_effect = ActionDeadlineExceeded
        self.execute("fresh=1 wait=.3")
        self.world.casts.run.assert_called_once()
        self.assertEqual(self.result()["status"], "timed_out")
        self.assertTrue(self.result()["sent"])
        self.assertFalse(self.play.used_targets[("cast-on", 1130, 51)])
        self.assertIsNone(self.world._action_deadline)

    def test_go_target_and_vehicle_use_the_correct_caster(self):
        self.near.kind = "go"
        self.play.objects_of.return_value = [self.near]
        self.play.vehicle = True
        self.play.vehicle_guid = 31
        self.play.control_bar = SimpleNamespace(owner=31, buttons=[(1130, 0)])
        with patch.object(cast_on.vehicles, "cast", return_value={"status": "executed", "cast_sequence": 4}) as cast:
            self.execute("go=1")
        self.assertEqual(cast.call_args.args, (self.world, 1130, 1, 31, 7))
        self.assertEqual(self.result()["kind"], "go")

    def test_malformed_options_cannot_start_travel(self):
        for opts in ("guid=0", "guid=7 guid=8", "guud=7", "go=1 aura=93", "go=2", "aura=0",
                     "aura=93 without-aura=93", "range=nan", "min=20", "wait=inf", "wait=-1"):
            with self.subTest(options=opts), self.assertRaises(ValueError):
                self.execute(opts)
        with self.assertRaises(GameplayStopped):
            self.execute("timeout=0")
        self.play.goto_object.assert_not_called()
        self.world.casts.run.assert_not_called()
