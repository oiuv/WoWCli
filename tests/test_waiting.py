import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import Mock, patch

from wowcli import cli, session


class WaitingTests(unittest.TestCase):
    def setUp(self):
        w = self.world = cli.WorldClient.__new__(cli.WorldClient)
        w.play = cli.PlayState.__new__(cli.PlayState)
        w.play.w = w
        w.play.stuck = Mock(side_effect=session.GameplayStopped("wait-for", "condition-timeout", 1, None))
        w.map_id, w.group_members = 1, {"first": 71}
        w.events = []
        w.event_log = session.EventLog(io.StringIO())
        w.login_time, w.plugins = 0, None
        self.now = 4.0
        self.on_tick = lambda: None
        self.steps = []

        def pump(seconds):
            self.steps.append(seconds)
            self.now += seconds
            self.on_tick()

        w.pump = pump
        clock = patch("time.monotonic", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        output = redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def run_wait(self, args):
        cli.run_verb(self.world, None, "wait-for " + args, strict=True)
        return self.receipt()

    def receipt(self, event="wait_result"):
        row = json.loads(self.world.event_log.stream.getvalue().splitlines()[-1])
        self.assertEqual(row["event"], event)
        return row["fields"]["data"]

    def test_wait_clips_the_final_step_and_checks_the_last_batch(self):
        self.on_tick = lambda: setattr(self.world, "map_id", 0 if len(self.steps) == 2 else 1)
        self.assertTrue(self.world.play._wait(lambda: self.world.map_id == 0, 0.31))
        self.assertEqual(len(self.steps), 2)
        self.assertAlmostEqual(self.steps[-1], 0.06)
        self.assertFalse(self.world.play._wait(lambda: False, 0))
        self.assertEqual(len(self.steps), 2)

    def test_current_world_state_matches_without_a_pump(self):
        row = self.run_wait("group members=1 map=1 timeout=0")
        self.assertEqual((row["status"], row["map"], row["members"]), ("matched", 1, 1))
        self.assertIsNone(row["event"])
        self.assertFalse(self.steps)

    def test_new_event_remains_matched_until_the_other_conditions_hold(self):
        def tick():
            if len(self.steps) == 1:
                self.world.emit("readycheck", event="start")
            elif len(self.steps) == 2:
                self.world.group_members["second"] = 72
                self.world.emit("group", members=2)

        self.on_tick = tick
        row = self.run_wait("evt=readycheck,group group members=2 map=1 timeout=0.5 required=1")
        self.assertEqual((row["status"], row["event"], row["elapsed_ms"]), ("matched", "readycheck", 200))
        self.assertEqual(row["expected"]["events"], ["readycheck", "group"])
        self.assertIsNone(self.world._wait_event)
        self.assertFalse(self.world.events)

    def test_old_events_are_ignored_and_new_runner_aliases_can_have_extra_fields(self):
        w = self.world
        w.events.append(("bf_queue_invite", 72, 3))
        w.emit("bf_queue_invite")
        row = self.run_wait("evt=bf_queue_invite timeout=.05")
        self.assertEqual((row["status"], row["elapsed_ms"], row["event"]), ("timeout", 50, None))
        w.play.stuck.assert_not_called()
        self.on_tick = lambda: w.events.append(("bf_queue_invite", 73, 8))
        self.assertEqual(self.run_wait("evt=readycheck_done,bf_queue_invite")["event"], "bf_queue_invite")
        self.on_tick = lambda: None
        self.assertEqual(self.run_wait("evt=bf_queue_invite timeout=0")["status"], "timeout")

    def test_required_timeout_emits_before_stopping_and_cleans_up_on_disconnect(self):
        with self.assertRaises(session.GameplayStopped):
            self.run_wait("evt=group timeout=.01 required=1")
        self.assertEqual(self.receipt()["status"], "timeout")
        self.assertIsNone(self.world._wait_event)
        self.on_tick = Mock(side_effect=ConnectionError())
        with self.assertRaises(ConnectionError):
            self.run_wait("evt=group")
        self.assertIsNone(self.world._wait_event)

    def test_expect_event_filters_fields_from_a_nested_wait(self):
        world = self.world
        session.emit_data(world, "quest_credit", {"quest": 62, "complete": True})
        attempt = 0

        def tick():
            nonlocal attempt
            attempt += 1
            if attempt == 1:
                session.emit_data(world, "quest_credit", {"quest": 63, "complete": True})
            elif attempt == 2:
                session.emit_data(world, "quest_credit", {"quest": 62, "complete": 1})
            elif attempt == 3:
                session.emit_data(world, "quest_credit", {"quest": 62, "complete": True})

        self.on_tick = tick
        cli.run_verb(world, None, "expect-event quest_credit match=data.quest=62 match=data.complete=true "
                     "timeout=.4 -- wait-for evt=quest_credit timeout=.5 required=1", strict=True)
        row = self.receipt("expect_event_result")
        self.assertEqual((row["status"], row["observed"], len(self.steps)),
                         ("matched", {"data.quest": 62, "data.complete": True}, 3))
        self.assertIsNone(world._wait_event)

    def test_expect_event_mismatch_and_timeout_stop_and_clear_the_observer(self):
        with self.assertRaises(session.GameplayStopped):
            cli.run_verb(self.world, None, "expect-event quest_credit timeout=0 -- wait 0", strict=True)
        self.assertEqual(self.receipt("expect_event_result")["status"], "timeout")
        self.assertIsNone(self.world._wait_event)

    def test_expect_event_matches_array_entries_and_reports_missing_indexes(self):
        self.on_tick = lambda: session.emit_data(self.world, "story_journal", {"entries": [{"event": "quest_claim"}]})
        cli.run_verb(self.world, None, "expect-event story_journal match=data.entries.0.event=quest_claim "
                     "timeout=0 -- wait .1", strict=True)
        self.assertEqual(self.receipt("expect_event_result")["status"], "matched")
        with self.assertRaises(session.GameplayStopped):
            cli.run_verb(self.world, None, "expect-event story_journal match=data.entries.1.event=quest_claim "
                         "timeout=0 -- wait .1", strict=True)
        result = self.receipt("expect_event_result")
        self.assertEqual((result["status"], result["missing"]), ("mismatch", ["data.entries.1.event"]))

        self.on_tick = lambda: session.emit_data(self.world, "location", {"map_id": 1})
        with self.assertRaises(session.GameplayStopped):
            cli.run_verb(self.world, None, "expect-event location match=data.map_id=0 timeout=0 -- wait .1",
                         strict=True)
        row = self.receipt("expect_event_result")
        self.assertEqual((row["status"], row["observed"]), ("mismatch", {"data.map_id": 1}))
        self.assertIsNone(self.world._wait_event)

    def test_expect_event_batch_budget_includes_the_inner_action_and_receipt_wait(self):
        args = Mock(max_session=0, hold=0)
        line = "expect-event map_go match=data.status=arrived timeout=6 -- map-go 12 42,65"
        self.assertEqual(cli._session_budget(args, [line]), 250)
        with self.assertRaises(ValueError):
            cli.run_verb(self.world, None, "expect-event map_go match=data.status=arrived "
                         "match=data.status=wrong_map -- map-go 12 42,65", strict=True)

    def test_batch_stops_at_invalid_commands_with_a_structured_error(self):
        self.world.client_catalog = None
        self.world.quest_discovery = cli.quests.QuestDiscovery(None)
        args = Mock(max_session=0, hold=0)
        cases = (("quest-nearbi 100", "quest-nearbi"), ("wait-for bogus=1", "wait-for"),
                 ("quest-nearby radius=100", "quest-nearby"), ("walk 10,20 30,40,50", "walk"))
        for line, verb in cases:
            with self.subTest(line=line):
                with self.assertRaises(SystemExit) as stopped:
                    cli.run_steps(self.world, args, [line, "wait 5"])
                self.assertEqual(stopped.exception.code, 1)
                receipt = self.receipt("script_error")
                self.assertEqual((receipt["verb"], receipt["status"], receipt["exit_code"]), (verb, "error", 1))
                self.assertTrue(receipt["error"])
                self.assertFalse(self.steps)

    def test_bad_conditions_do_not_enter_a_wait(self):
        for args in ("", "group", "map=1 map=2", "map=-1", "evt=x,", "evt=", "members=0", "members=41",
                     "evt=foo timeout=inf", "map=0 timeout=nan", "map=1 required=yes", "ev=foo", "map=1 extra"):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.run_wait(args)
        self.assertFalse(self.steps)
