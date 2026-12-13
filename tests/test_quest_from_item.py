import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import item_templates


GUID = 0x4000000000000061
QUEST = 26353


class QuestFromItemTests(unittest.TestCase):
    def setUp(self):
        self.bags = [(255, 23, GUID, 1357, 1)]
        self.state = "none"
        self.play = SimpleNamespace(inventory=lambda: self.bags, quest_status=lambda q: self.state, is_dead=lambda: False,
                                    questgiver_query=Mock(), _wait=lambda check, timeout: check(),
                                    quest_details={"quest": QUEST, "giver_guid": str(GUID)}, request_items=None, quest_invalid=(1, 7))
        templates = item_templates.ItemTemplates()
        templates.fetch = Mock()
        templates.records[1357] = item_templates.ItemTemplate("Map", (0, 0, 0), 0, 0, start_quest=QUEST)
        self.detail = {"found": True, "title": "Treasure", "summary": "Find a clue", "source_item": 0,
                       "min_level": 9, "objectives": []}
        self.world = SimpleNamespace(play=self.play, item_templates=templates, quest_accept=Mock(),
                                     quest_discovery=SimpleNamespace(quest=Mock(return_value=self.detail)), emit=Mock())

    def send(self, args):
        cli.run_verb(self.world, None, "quest-from-item " + args, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("quest_from_item",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_preview_and_wrong_confirmation_never_open_the_giver(self):
        result = self.send("1357")
        self.assertEqual((result["status"], result["quest"], result["title"]), ("preview", QUEST, "Treasure"))
        for args in ("1357 accept=1", "1357 accept=0", "1357 accept=true", "1357 confirm=26353"):
            with self.assertRaises(ValueError):
                self.send(args)
        self.play.questgiver_query.assert_not_called()
        self.world.quest_accept.assert_not_called()

    def test_matching_offer_is_accepted_by_guid_and_consumption_observed(self):
        def accept(quest, guid):
            self.assertEqual((quest, guid), (QUEST, GUID))
            self.bags.clear()
            self.state = "incomplete"
        self.play.questgiver_query.side_effect = lambda guid, quest: setattr(
            self.play, "quest_details", {"quest": quest, "giver_guid": str(guid)})
        self.world.quest_accept.side_effect = accept
        result = self.send("255 23 accept=26353")
        self.play.questgiver_query.assert_called_once_with(GUID, QUEST)
        self.assertEqual((result["status"], result["stage"], result["quest_status"]), ("accepted", "accept", "incomplete"))
        self.assertEqual(result["item"]["remaining_count"], 0)

    def test_automatic_acceptance_and_in_log_repeat_do_not_send_a_second_accept(self):
        self.detail.update(source_item=1357, objectives=[{"type": 1, "object": 1357}])
        self.play.questgiver_query.side_effect = lambda *a: setattr(self, "state", "complete")
        result = self.send(f"{GUID} accept={QUEST}")
        self.assertTrue(result["required_for_objective"])
        self.assertEqual((result["stage"], result["status"], result["item"]["remaining_count"]), ("query", "accepted", 1))
        self.assertEqual(self.send(f"1357 accept={QUEST}")["status"], "already_in_log")
        self.play.questgiver_query.assert_called_once()
        self.world.quest_accept.assert_not_called()

    def test_stale_details_mismatched_offer_and_rejection_are_not_success(self):
        self.assertEqual(self.send("1357 accept=26353")["status"], "unconfirmed")
        self.play.questgiver_query.side_effect = lambda *a: setattr(
            self.play, "quest_details", {"quest": QUEST, "giver_guid": str(GUID + 1)})
        self.assertEqual(self.send("1357 accept=26353")["status"], "unconfirmed")
        self.play.questgiver_query.side_effect = lambda *a: setattr(
            self.play, "quest_details", {"quest": QUEST + 1, "giver_guid": str(GUID)})
        self.assertEqual(self.send("1357 accept=26353")["status"], "unconfirmed")
        self.play.questgiver_query.side_effect = lambda *a: setattr(self.play, "quest_invalid", (5, 6))
        result = self.send("1357 accept=26353")
        self.assertEqual((result["status"], result["reason"], result["stage"]), ("rejected", "wrong_race", "query"))
        self.world.quest_accept.assert_not_called()

    def test_item_removed_while_waiting_for_offer_cancels_the_accept_packet(self):
        def query(*args):
            self.play.quest_details = {"quest": QUEST, "giver_guid": str(GUID)}
            self.bags.clear()
        self.play.questgiver_query.side_effect = query
        self.assertEqual(self.send("1357 accept=26353")["status"], "inventory_changed")
        self.world.quest_accept.assert_not_called()

    def test_other_items_and_missing_quest_data_are_distinct(self):
        self.world.quest_discovery.quest.return_value = {"found": False}
        self.assertEqual(self.send("1357 accept=26353")["status"], "quest_unavailable")
        self.world.item_templates.records[1357] = item_templates.ItemTemplate("Book", (0, 0, 0), 0, 0)
        self.assertEqual(self.send("1357")["status"], "not_a_starter")
        self.play.questgiver_query.assert_not_called()
