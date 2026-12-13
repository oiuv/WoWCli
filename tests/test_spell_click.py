import json
import unittest
from unittest.mock import Mock

from wowcli import cli


class SpellClickTests(unittest.TestCase):
    def setUp(self):
        self.world = cli.WorldClient.__new__(cli.WorldClient)
        vars(self.world).update(char_guid=1, pos=(0., 0., 1.), map_id=1, on_transport=False,
                                emit=Mock(), move_stop=Mock(), _action_deadline=None, pump=Mock(),
                                spellclick=Mock())
        self.play = self.world.play = cli.PlayState(self.world)
        self.play.walk_to = Mock(return_value="ok")
        self.play.face = Mock()
        for guid in (5, 7):
            obj = self.play.objs[guid] = cli.TrackedObject(guid, 3)
            obj.fields.update({cli.UF_ENTRY: 34775, cli.UF_UNIT_HEALTH: 200})
            obj.pos = (float(guid), 0., 1.)

    def click(self, opts="", *, stopped=False):
        line = "spellclick 34775 " + opts
        self.world.emit.reset_mock()
        if stopped:
            with self.assertRaises(cli.session.GameplayStopped):
                cli.run_verb(self.world, None, line, strict=True)
        else:
            cli.run_verb(self.world, None, line, strict=True)
        self.assertIsNone(self.world._action_deadline)
        event, = [call for call in self.world.emit.call_args_list if call.args == ("spellclick_result",)]
        return json.loads(event.kwargs["data"])

    def board(self, guid, seat=0):
        self.play.vehicle = True
        self.play.vehicle_guid, self.play.vehicle_seat = guid, seat

    def test_optional_guid_cannot_click_another_or_dead_spawn(self):
        self.play.objs[7].fields[cli.UF_UNIT_HEALTH] = 0
        for opts in ("guid=7 optional=1", "guid=8 optional=1", "guid=8 wait=0"):
            row = self.click(opts, stopped="wait=0" in opts)
            self.assertEqual((row["status"], row["sent"], row["guid"]), ("not_visible", False, None))
        self.world.spellclick.assert_not_called()
        self.play.walk_to.assert_not_called()

    def test_exact_guid_can_repeat_without_changing_fresh_history(self):
        self.assertEqual(self.click()["guid"], "5")
        self.assertEqual(self.click()["guid"], "7")
        self.assertEqual(self.click("optional=1")["status"], "not_visible")
        row = self.click("guid=0x7 optional=1")
        self.assertEqual((row["status"], row["requested_guid"], row["guid"]), ("sent", "7", "7"))
        self.assertTrue(row["sent"])
        self.assertEqual(self.click("fresh=0")["guid"], "5")
        self.assertEqual(self.play.used_targets, {("spellclick", 34775): {5, 7}})

    def test_seat_zero_and_repeated_request(self):
        self.world.spellclick.side_effect = self.board
        row = self.click("guid=7 vehicle=1 wait=0")
        self.assertEqual((row["status"], row["same_vehicle"], row["vehicle"]["seat"]), ("boarded", True, 0))
        row = self.click("guid=7 vehicle=1")
        self.assertEqual((row["status"], row["sent"]), ("already_boarded", False))
        row = self.click("guid=5 vehicle=1", stopped=True)
        self.assertEqual((row["status"], row["sent"], row["vehicle"]["vehicle_guid"]),
                         ("different_vehicle", False, "7"))
        self.world.spellclick.assert_called_once_with(7)
        self.play.walk_to.assert_called_once()

    def test_proxy_can_board_a_different_vehicle(self):
        self.world.spellclick.side_effect = lambda guid: self.board(7, 1)
        row = self.click("vehicle=1 wait=0")
        self.assertEqual((row["guid"], row["status"], row["same_vehicle"], row["vehicle"]["vehicle_guid"]),
                         ("5", "boarded", False, "7"))

    def test_guid_without_seat_not_confirmed(self):
        self.world.spellclick.side_effect = lambda guid: self.board(guid, None)
        row = self.click("vehicle=1 wait=0", stopped=True)
        self.assertEqual((row["status"], row["sent"]), ("not_boarded", True))
        self.assertEqual(self.click("vehicle=1", stopped=True)["status"], "boarding_in_progress")
        self.world.spellclick.assert_called_once_with(5)

    def test_timeout_reports_if_request_was_sent(self):
        self.world.pump.side_effect = cli.session.ActionDeadlineExceeded
        for guid, sent in ((8, False), (5, True)):
            row = self.click(f"guid={guid} vehicle=1", stopped=True)
            self.assertEqual((row["status"], row["sent"]), ("timed_out", sent))
        self.world.spellclick.assert_called_once_with(5)

    def test_bad_arguments_do_not_send(self):
        for arg in ("guid=0", "guid=5 guid=7", "range=nan", "wait=-1", "vehicle=2", "extra"):
            with self.subTest(arg=arg), self.assertRaises(ValueError):
                self.click(arg)
        self.world.spellclick.assert_not_called()

    def test_direct_guid_still_sends_without_walking(self):
        guid = 17388547518765204549
        cli.run_verb(self.world, None, f"spellclick {guid}", strict=True)
        self.world.spellclick.assert_called_once_with(guid)
        self.play.walk_to.assert_not_called()
