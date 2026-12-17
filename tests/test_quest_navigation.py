from contextlib import nullcontext
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.gameplay import quest_navigation, quest_route


def marker(blob, points, *, objective=0, map_id=0):
    return {"blob": blob, "objective_index": objective, "map": map_id, "points": points}


class QuestNavigationTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(map_id=0, pos=(0, 0, 80), play=Mock())
        self.nav = Mock()

    def travel(self, markers, height=None):
        return quest_navigation.walk(self.world, self.nav, markers, 76, 0, height, 180.0)

    def test_region_with_no_center_surface_recovers_at_a_supplied_point(self):
        pin = marker(2, [[0, 12]])
        region = marker(1, [[20, 10], [40, 10], [30, 40]])
        self.nav.height.side_effect = lambda m, x, y, all_levels: [45] if (x, y) == (20, 10) else []
        self.world.play.nav_path.side_effect = lambda start, end: ([start, end], "ok")
        self.world.play.walk_to.return_value = "ok"

        row = self.travel([pin, region])
        self.assertEqual((row["marker_blob"], row["destination"]), (1, (20, 10, 45)))
        self.nav.height.assert_any_call(0, 30, 20, all_levels=True)
        self.nav.height.assert_any_call(0, 20, 10, all_levels=True)
        flags = self.world.play.walk_to.call_args.kwargs
        self.assertTrue(flags["require_path"])
        self.assertTrue(flags["stop_on_transfer"])
        self.assertEqual(flags["timeout"], 180)
        self.assertEqual(flags["pathfinder"](self.world.pos, row["destination"])[1], "ok")

    def test_disconnected_floor_falls_back_and_explicit_floor_stays_selected(self):
        self.nav.height.return_value = [25, 80]
        self.world.play.nav_path.side_effect = lambda start, end: (
            ([start, (12, 10, 80)], "partial") if end[2] == 80 else ([start, end], "ok")
        )
        self.world.play.walk_to.return_value = "ok"
        points = [marker(1, [[20, 30]])]
        self.assertEqual(self.travel(points)["destination"], (20, 30, 25))
        self.assertEqual(self.travel(points, 25)["destination"], (20, 30, 25))
        with self.assertRaisesRegex(ValueError, "no reachable surface"):
            self.travel(points, 80)
        self.assertEqual(self.world.play.walk_to.call_count, 2)

    def test_preview_reports_the_navigation_detour_and_never_starts_walking(self):
        target = marker(1, [[20, 10], [40, 10], [30, 40]])
        target["floor"] = 2
        self.nav.height.side_effect = lambda m, x, y, all_levels: [80] if (x, y) == (20, 10) else []
        self.world.play.nav_path.side_effect = lambda start, end: ([start, (20, 0, 80), end], "ok")
        row = quest_navigation.walk(self.world, self.nav, [target], 76, 0, None, 12, preview=True)
        self.assertEqual((row["status"], row["marker_blob"], row["marker_floor"], row["point_source"]),
                         ("route_available", 1, 2, "boundary"))
        self.assertEqual(row["path_length"], 30.0)
        self.assertEqual(row["waypoint_count"], 3)
        self.assertEqual(row["path_end"], row["destination"])
        self.assertEqual(row["position"], self.world.pos)
        self.world.play.walk_to.assert_not_called()

    def test_multi_quest_preview_orders_checked_legs_without_walking(self):
        self.world.action_budget = lambda _: nullcontext()
        self.world.check_action_budget = Mock()
        self.world.play.quest_status.side_effect = lambda quest: "complete"
        self.world.play.quest_log.return_value = {10: {}, 20: {}, 30: {}}
        self.nav.height.return_value = [80]
        discovery = SimpleNamespace(quests={}, prime_quests=Mock(), lookup_marker_batch=Mock(return_value={
            10: [marker(1, [[10, 0]], objective=-1)],
            20: [marker(1, [[0, 20]], objective=-1)],
            30: [marker(1, [[40, 0]], objective=-1, map_id=1)],
        }))

        def path(start, end):
            if start == self.world.pos and end[:2] == (10, 0):
                return [start, (0, -30, 80), end], "ok"
            return [start, end], "ok"

        self.world.play.nav_path.side_effect = path
        data = quest_route.preview(self.world, discovery, None, self.nav, [])
        a, b = data["stops"]
        self.assertEqual((a["quest"], b["quest"]), (20, 10))
        self.assertEqual(b["from_position"], a["path_end"])
        self.assertEqual(data["skipped"], [{"quest": 30, "reason": "no_eligible_marker_on_map"}])
        self.world.play.walk_to.assert_not_called()

    def test_no_matching_marker_does_not_move(self):
        with self.assertRaisesRegex(ValueError, "no matching quest marker"):
            self.travel([marker(1, [[20, 30]], map_id=1), marker(2, [[20, 30]], objective=-1)])
        self.world.play.walk_to.assert_not_called()

    def test_parameters_are_bounded_and_turn_in_remains_the_default(self):
        self.assertEqual(quest_navigation.arguments(["76"]), (76, -1, None, 180.0, False, None))
        self.assertEqual(quest_navigation.arguments(["76", "0", "z=-56", "timeout=90"]), (76, 0, -56, 90, False, None))
        self.assertEqual(quest_navigation.arguments(["76", "0", "preview=1"]), (76, 0, None, 12.0, True, None))
        for args in ([], ["76", "z=nan"], ["76", "timeout=inf"], ["76", "timeout=0"],
                     ["76", "z=10", "z=20"], ["0"], ["76", "altitude=76"], ["76", "preview=other"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                quest_navigation.arguments(args)
