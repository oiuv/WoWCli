import unittest
from copy import deepcopy

from wowcli.plugins import PluginContext, quest_runner


QUEST = 25172
ENTRY = 39317
GOAL = 256783


class QuestFixture:
    def __init__(self):
        self.actions = []
        self.marker_rows = [
            {"objective": GOAL, "map": 0, "objective_index": 0, "points": [[1, 1]]},
            {"objective": GOAL, "map": 1, "objective_index": 3, "points": [[2, 2]]},
            {"objective": 0, "map": 1, "objective_index": -1, "points": [[3, 3]]},
        ]
        self.journal = {"quest": QUEST, "title": "Invaders in Our Home", "status": "incomplete",
                        "objectives": [{"id": GOAL, "object": ENTRY, "type": 0, "storage": 1,
                                        "complete": False, "amount": 7, "progress": 2}]}
        self.nearby = []
        self.combat_stops = False

    def run(self, command):
        verb = command.split()[0]
        self.actions.append(command)
        if verb == "quest-journal":
            data = {"quests": [self.journal]}
        elif verb == "quest-poi":
            data = {"markers": self.marker_rows}
        elif verb == "state":
            verb, data = "player-state", {"map": 1, "dead": False}
        elif verb == "nearby":
            data = {"objects": self.nearby}
        elif verb == "kill":
            goal = self.journal["objectives"][0]
            if self.combat_stops:
                goal["progress"] += 1
                raise SystemExit(3)
            goal.update(progress=goal["amount"], complete=True)
            if all(item["complete"] for item in self.journal["objectives"]):
                self.journal["status"] = "complete"
            return []
        elif verb == "quest-go":
            return []
        elif verb == "quest-offer":
            data = {"status": "offered", "choices": [{"entry": 1420}], "xp": 440}
        else:
            raise AssertionError(f"unexpected command {command!r}")
        return [{"event": verb.replace("-", "_"), "fields": {"data": deepcopy(data)}}]

    @property
    def context(self):
        return PluginContext(self.run)


class QuestRunnerTests(unittest.TestCase):
    def test_plan_selects_the_current_map_marker_and_does_not_move(self):
        game = QuestFixture()
        result = quest_runner.plan(game.context, [str(QUEST)])
        self.assertEqual(result["status"], "planned")
        self.assertEqual(result["steps"], [{"objective": GOAL, "entry": ENTRY, "storage": 1,
                                           "marker": 3, "current": 2, "required": 7}])
        self.assertEqual(game.actions, [f"quest-journal {QUEST}", "state", f"quest-poi {QUEST}"])

    def test_run_fights_only_the_remaining_count_then_previews_reward(self):
        game = QuestFixture()
        result = quest_runner.run(game.context, [str(QUEST), "giver=3143"])
        self.assertEqual((result["status"], result["quest_status"]), ("ready_to_turn_in", "complete"))
        self.assertEqual(result["steps"][0]["current"], 7)
        self.assertEqual(result["reward_offer"]["choices"], [{"entry": 1420}])
        self.assertEqual([action for action in game.actions if action.startswith(("kill ", "quest-go ", "quest-offer "))],
                         [f"quest-go {QUEST} 3", f"kill {ENTRY} count=5 quest={QUEST} "
                          f"until=obj:{QUEST}:1:7 loot=1 timeout=120", f"quest-go {QUEST}", f"quest-offer 3143 {QUEST}"])

    def test_partial_combat_reports_confirmed_progress_and_skips_turn_in(self):
        game = QuestFixture()
        game.combat_stops = True
        result = quest_runner.run(game.context, [str(QUEST), "giver=3143"])
        self.assertEqual((result["status"], result["reason"]), ("incomplete", "action_stopped"))
        self.assertEqual(result["steps"][0]["current"], 3)
        self.assertNotIn(f"quest-offer 3143 {QUEST}", game.actions)

    def test_mixed_quest_advances_the_combat_goal_and_reports_manual_item(self):
        game = QuestFixture()
        game.journal["objectives"].append({"id": 256785, "object": 4862, "type": 1, "complete": False,
                                          "amount": 7, "progress": 0})
        result = quest_runner.run(game.context, [str(QUEST)])
        self.assertEqual(result["status"], "manual_required")
        self.assertEqual(result["steps"][0]["current"], 7)
        self.assertEqual(result["manual_objectives"], [
            {"objective": 256785, "target": 4862, "reason": "unsupported_objective"},
        ])

    def test_plan_can_use_a_visible_unit_without_a_map_marker(self):
        game = QuestFixture()
        game.marker_rows = []
        game.nearby = [{"alive": True}]
        result = quest_runner.plan(game.context, [str(QUEST)])
        self.assertEqual(result["status"], "planned")
        self.assertIsNone(result["steps"][0]["marker"])
