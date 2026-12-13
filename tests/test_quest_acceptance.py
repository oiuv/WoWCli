import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import PlayState


class QuestAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.giver = SimpleNamespace(guid=19, position=lambda: (2, 1, 3))
        self.world = SimpleNamespace(emit=Mock(), quest_discovery=SimpleNamespace(menu={"guid": 19}),
                                     gossip={"guid": 19}, gameobject_use=Mock(), quest_accept=Mock())
        self.play = SimpleNamespace(w=self.world, quest_details=None, quest_invalid=(10, 1),
                                    goto_object=Mock(return_value=self.giver), face=Mock(),
                                    questgiver_hello=Mock(), questgiver_query=Mock(), quest_status=Mock(return_value="none"),
                                    quest_state_str=Mock(return_value="27003:incomplete"),
                                    ok=Mock(), stuck=Mock(side_effect=SystemExit(3)))
        self.world.play = self.play
        self.replies = []

        def wait(condition, timeout):
            if not condition() and self.replies:
                self.replies.pop(0)()
                self.assertTrue(condition())
            return condition()

        self.play._wait = wait

    def accept(self, *, go=False, fails=False):
        def run():
            PlayState.accept(self.play, "accept", ["44833", "27003"], 44833, 27003, {"go": str(int(go))})

        if fails:
            with self.assertRaises(SystemExit) as error:
                run()
            self.assertEqual(error.exception.code, 3)
        else:
            run()
        self.world.emit.assert_called_once()
        self.assertEqual(self.world.emit.call_args.args, ("quest_accept_result",))
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual(result["quest"], 27003)
        if result["status"] != "already_in_log":
            self.assertEqual(result.pop("giver_guid"), "19")
        self.assertFalse(self.replies)
        return result

    def test_query_rejection_stops_before_accept_and_preserves_zero(self):
        self.replies = [lambda: setattr(self.world, "gossip", {"guid": 19}),
                        lambda: setattr(self.play, "quest_invalid", (11, 0))]
        result = self.accept(fails=True)
        self.assertEqual(result, {"quest": 27003, "status": "rejected", "quest_status": "none",
                                  "stage": "query", "reason": "unspecified", "reason_code": 0})
        self.play.questgiver_query.assert_called_once_with(19, 27003)
        self.world.quest_accept.assert_not_called()

    def test_gameobject_open_rejection_stops_without_query(self):
        self.replies = [lambda: setattr(self.play, "quest_invalid", (11, 1))]
        result = self.accept(go=True, fails=True)
        self.assertEqual((result["stage"], result["reason"], result["reason_code"]), ("open", "low_level", 1))
        self.world.gameobject_use.assert_called_once_with(19)
        self.play.questgiver_query.assert_not_called()
        self.world.quest_accept.assert_not_called()

    def test_full_log_stops_after_one_request(self):
        self.replies = [lambda: setattr(self.play, "quest_details", {"quest": 27003, "giver_guid": "19"}),
                        lambda: setattr(self.play, "quest_invalid", (11, -1))]
        result = self.accept(fails=True)
        self.assertEqual((result["stage"], result["reason"], result["reason_code"]), ("accept", "quest_log_full", None))
        self.world.quest_accept.assert_called_once_with(27003, 19)
        self.play.questgiver_hello.assert_called_once_with(19)

    def test_auto_accept_does_not_repeat_the_request(self):
        self.replies = [lambda: setattr(self.play.quest_status, "return_value", "complete")]
        self.assertEqual(self.accept(), {"quest": 27003, "status": "accepted", "quest_status": "complete"})
        self.play.questgiver_query.assert_not_called()
        self.world.quest_accept.assert_not_called()

    def test_gameobject_accepts_after_a_fresh_list_and_query(self):
        self.replies = [lambda: setattr(self.world.quest_discovery, "menu", {"guid": 19}),
                        lambda: setattr(self.play, "quest_details", {"quest": 27003, "giver_guid": "19"}),
                        lambda: setattr(self.play.quest_status, "return_value", "incomplete")]
        self.assertEqual(self.accept(go=True)["status"], "accepted")
        self.play.questgiver_query.assert_called_once_with(19, 27003)
        self.world.quest_accept.assert_called_once_with(27003, 19)

    def test_already_in_log_does_not_move(self):
        self.play.quest_status.return_value = "incomplete"
        self.assertEqual(self.accept()["status"], "already_in_log")
        self.play.goto_object.assert_not_called()

    def test_silence_is_unconfirmed_not_a_refusal(self):
        result = self.accept(fails=True)
        self.assertEqual(result, {"quest": 27003, "status": "unconfirmed", "quest_status": "none"})
        self.assertEqual(self.world.quest_accept.call_count, 3)
