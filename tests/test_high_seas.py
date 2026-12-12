import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import high_seas


class HighSeasPathTests(unittest.TestCase):
    start = (2450.91, -4094.75, 15.39)
    end = (2457.84, -4115.81, 20.84)
    blocked = None, "deck_unreachable"

    def test_connected_deck_uses_complete_path_even_when_partial_is_allowed(self):
        world = SimpleNamespace(map_id=1099)
        terrain = Mock()
        terrain.find_path.return_value = [self.start, (2455., -4102., 14.8), self.end]
        with patch.object(cli, "nav_module", return_value=terrain):
            points, result = cli.PlayState(world).nav_path(self.start, self.end, step=1., z_lift=0.25)
        terrain.find_path.assert_called_once_with(1099, self.start, self.end, step=1., allow_partial=False)
        self.assertEqual(result, "ok")
        self.assertAlmostEqual(points[1][2], 15.05)

    def test_missing_or_detached_decks_never_fall_back_to_a_straight_line(self):
        terrain = Mock()
        for result in (None, [], [self.start], [self.end]):
            terrain.find_path.return_value = result
            self.assertEqual(high_seas.path(terrain, self.start, self.end, None, .5), self.blocked)
        terrain.find_path.side_effect = RuntimeError("no mesh")
        self.assertEqual(high_seas.path(terrain, self.start, self.end, None, .5), self.blocked)
        self.assertEqual(high_seas.path(None, self.start, self.end, None, .5), self.blocked)


class HighSeasRideTests(unittest.TestCase):
    def setUp(self):
        self.go = SimpleNamespace(guid=17, entry=216076, go_flags=32, kind="go",
                                  position=lambda: (2440.59, -4083.18, .78))
        self.events = []
        self.world = w = SimpleNamespace(
            char_guid=12, map_id=1099, pos=(2440.59, -4083.18, .04), on_transport=False,
            _mguid=lambda: 12, gameobject_use=Mock(),
            emit=lambda event, data: self.events.append((event, json.loads(data))),
        )
        self.play = w.play = SimpleNamespace(
            vehicle=False, vehicle_guid=None, vehicle_seat=None, pending_worldport=None,
            me=lambda: True, is_dead=lambda: False, on_taxi=lambda: False,
            flight=SimpleNamespace(airborne=False), rooted=False, own_spline=None,
            objs={17: self.go, 22: SimpleNamespace(entry=67331)},
            objects_of=lambda entry, kinds: [self.go] if self.go.entry == entry else [],
            _wait=self.wait,
        )
        self.landing = (2444.25, -4082.86, 8.79)

    def wait(self, check, timeout, step):
        if self.play.vehicle:
            self.play.vehicle = False
            self.world.pos = self.landing
        else:
            self.play.vehicle = True
            self.play.vehicle_guid, self.play.vehicle_seat = 22, 0
        return check()

    def call(self, line):
        cli.run_verb(self.world, None, "high-seas " + line)
        event, result = self.events[-1]
        self.assertEqual(event, "high_seas_result")
        return result

    def test_status_and_confirmed_climb(self):
        net = self.call("status")["nets"][0]
        self.assertEqual((net["entry"], net["blocks"], net["in_range"]), (216076, [], True))
        self.world.gameobject_use.assert_not_called()
        result = self.call("climb 216076 timeout=8")
        self.world.gameobject_use.assert_called_once_with(17)
        self.assertEqual(self.events[-2][1]["vehicle_entry"], 67331)
        self.assertEqual(result["status"], "arrived")

    def test_ladders_share_an_entry_but_land_on_different_ships(self):
        self.go.entry = 216077
        for pt, landing in (((2349., -4097., -4.3), (2343.30, -4103.92, 21.85)),
                            ((2155., -4201., -4.), (2165.21, -4201.07, 21.80))):
            self.go.position = lambda: pt
            self.world.pos, self.landing = (*pt[:2], 0.), landing
            self.assertEqual(self.call("climb")["status"], "arrived")

    def test_no_request_when_unavailable_or_blocked(self):
        self.assertEqual(self.call("climb 216078")["status"], "net_unavailable")
        self.go.go_flags |= 16
        self.assertEqual(self.call("climb")["status"], "interaction_blocked")
        self.go.go_flags = 32
        self.world.pos = self.landing
        self.assertEqual(self.call("climb")["status"], "out_of_range")
        self.play.vehicle = True
        self.assertEqual(self.call("climb")["status"], "movement_unavailable")
        self.play.is_dead = lambda: True
        self.assertEqual(self.call("climb")["status"], "character_unavailable")
        self.world.map_id = 1
        self.assertEqual(self.call("status")["status"], "outside_scenario")
        self.world.gameobject_use.assert_not_called()

    def test_wrong_vehicle_or_position_cannot_confirm_a_ride(self):
        self.landing = self.world.pos
        self.assertEqual(self.call("climb")["status"], "landing_unconfirmed")
        self.play.objs[22].entry = 1
        self.assertEqual(self.call("climb")["status"], "boarding_unconfirmed")

    def transfer(self):
        self.world.spellclick = Mock()
        self.play.face = Mock()
        unit = self.play.objs[22] = SimpleNamespace(
            guid=22, entry=71331, kind="unit", npc_flags=high_seas.SPELLCLICK, unit_flags=0,
            alive=lambda: True, position=lambda: (2457.84, -4115.81, 20.84),
        )
        self.play.objects_of = lambda entry, kinds: [unit] if entry == unit.entry and "unit" in kinds else []
        self.landing = (2334.34, -4210.11, 11.17)

        def walk(goal, *args, **kwargs):
            self.assertTrue(kwargs["require_path"])
            self.world.pos = goal()
            return "ok"
        self.play.walk_to = Mock(side_effect=walk)
        return unit

    def test_transfer_walks_then_waits_for_the_selected_ride_and_destination(self):
        unit = self.transfer()
        self.assertTrue(self.call("status")["transfers"][0]["available"])
        self.play.walk_to.assert_not_called()
        self.assertEqual(self.call("cross 71331 timeout=30")["status"], "arrived")
        self.play.walk_to.assert_called_once()
        self.play.face.assert_called_once_with(unit.position())
        self.world.spellclick.assert_called_once_with(unit.guid)
        self.assertEqual(self.events[-2][1]["vehicle_guid"], str(unit.guid))

    def test_last_transfer_uses_the_visible_entry_and_admiral_deck(self):
        unit = self.transfer()
        self.assertEqual(self.call("cross 71167")["status"], "transfer_unavailable")
        self.world.spellclick.assert_not_called()
        unit.entry = 71167
        unit.position = lambda: (2314.04, -4203.57, 22.22)
        self.world.pos = (2334.715, -4210.05, 11.14724)
        self.landing = (2176.30, -4230.66, 14.13)
        route, = self.call("status")["transfers"]
        self.assertEqual(route["entry"], 71167)
        self.assertEqual(route["landing"], list(self.landing))
        self.assertEqual(self.call("cross")["status"], "arrived")
        self.world.spellclick.assert_called_once_with(unit.guid)
        self.assertEqual(self.events[-2][1]["vehicle_entry"], 71167)

    def test_second_ship_cannot_confirm_a_landing_on_the_last_ship(self):
        unit = self.transfer()
        unit.entry = 71167
        self.assertEqual(self.call("cross 71167")["status"], "landing_unconfirmed")

    def test_transfer_must_be_selectable_before_and_after_walking(self):
        unit = self.transfer()
        unit.unit_flags = high_seas.NOT_SELECTABLE
        self.assertFalse(self.call("status")["transfers"][0]["available"])
        self.assertEqual(self.call("cross")["status"], "interaction_blocked")
        self.play.walk_to.assert_not_called()
        unit.unit_flags = 0

        def lose_route(*args, **kwargs):
            unit.npc_flags = 0
            return "ok"

        self.play.walk_to.side_effect = lose_route
        self.assertEqual(self.call("cross")["status"], "transfer_unavailable")
        self.world.spellclick.assert_not_called()

    def test_failed_approach_or_another_deck_never_sends_a_click(self):
        self.assertEqual(self.call("cross")["status"], "transfer_unavailable")
        self.transfer()
        self.play.walk_to.side_effect = lambda *args, **kwargs: "stuck"
        self.assertEqual(self.call("cross")["status"], "approach_failed")
        self.play.walk_to.side_effect = lambda *args, **kwargs: "ok"
        self.assertEqual(self.call("cross")["status"], "out_of_range")
        self.world.spellclick.assert_not_called()

    def test_matching_entry_on_a_different_vehicle_does_not_count(self):
        self.transfer()
        self.play.objs[45] = SimpleNamespace(entry=71331)

        def other(check, timeout, step):
            self.play.vehicle, self.play.vehicle_guid, self.play.vehicle_seat = True, 45, 0
            return check()

        self.play._wait = other
        self.assertEqual(self.call("cross")["status"], "boarding_unconfirmed")

    def rope(self, back=False):
        self.go.entry = 216074 if back else 219270
        start = (2352.08, -4125.21, 15.84) if back else (2311.34, -4216.54, 12.71)
        self.go.position = lambda: start
        self.play.objs[22].entry = 67327 if back else 70779
        self.landing = (2334.715, -4210.05, 12.28398) if back else (2339.795, -4139.736, 17.66394)
        self.play.face = Mock()
        self.play.pos_corrected = 0
        self.world.orientation = 0.
        self.world.pump = Mock()
        self.world.move_fall = Mock(side_effect=lambda point, *args, **kwargs: setattr(self.world, "pos", point))

        def approach(goal, *args, **kwargs):
            self.assertTrue(kwargs["require_path"])
            self.world.pos = goal()
            return "ok"
        self.play.walk_to = Mock(side_effect=approach)

    def test_zipline_walks_boards_and_lands_on_deck_below_release(self):
        self.rope()
        row, = self.call("status")["ziplines"]
        self.assertEqual((row["entry"], row["vehicle_entry"], row["blocks"]), (219270, 70779, []))
        self.assertEqual(self.call("zip")["status"], "arrived")
        self.world.gameobject_use.assert_called_once_with(17)
        self.play.walk_to.assert_called_once()
        self.assertEqual(self.events[-2][1]["status"], "boarded")
        self.assertTrue(self.world.move_fall.call_args.kwargs["landed"])
        self.assertAlmostEqual(self.world.pos[2], 14.31148)

    def test_return_zipline_uses_different_vehicle_and_deck(self):
        self.rope(back=True)
        self.world.pos = self.go.position()
        result = self.call("zip 216074 timeout=45")
        self.assertEqual(result["status"], "arrived")
        self.play.walk_to.assert_not_called()
        self.assertEqual(result["target"]["vehicle_entry"], 67327)
        self.assertAlmostEqual(self.world.pos[2], 11.14724)

    def test_locked_missing_or_wrong_ride_cannot_confirm_arrival(self):
        self.rope()
        self.go.go_flags |= 4
        self.assertEqual(self.call("zip 216074")["status"], "zipline_unavailable")
        self.assertEqual(self.call("zip")["status"], "interaction_blocked")
        self.world.gameobject_use.assert_not_called()
        self.play.walk_to.assert_not_called()
        self.go.go_flags = 32
        self.play.objs[22].entry = 67327
        self.assertEqual(self.call("zip")["status"], "boarding_unconfirmed")
        self.world.move_fall.assert_not_called()

    def test_teammate_using_rope_does_not_cancel_the_walk(self):
        self.rope(back=True)

        def passing_teammate(goal, *args, **kwargs):
            self.go.go_flags = 33
            self.assertEqual(goal(), self.go.position())
            self.go.go_flags = 32
            self.world.pos = goal()
            return "ok"

        self.play.walk_to.side_effect = passing_teammate
        self.assertEqual(self.call("zip")["status"], "arrived")
        self.world.gameobject_use.assert_called_once_with(17)

    def test_busy_rope_on_arrival_is_rechecked_before_interaction(self):
        self.rope()

        def walk(goal, *args, **kwargs):
            self.world.pos = goal()
            self.go.go_flags = 33
            return "ok"

        def wait_for_rope(check, timeout, step):
            self.assertFalse(check())
            self.world.gameobject_use.assert_not_called()
            self.go.go_flags = 36
            return check()

        self.play.walk_to.side_effect = walk
        self.play._wait = wait_for_rope
        result = self.call("zip")
        self.assertEqual(result["status"], "interaction_blocked")
        self.assertEqual(result["target"]["blocks"], ["condition"])
        self.world.gameobject_use.assert_not_called()

    def test_resume_only_from_observed_release_and_without_reboarding(self):
        self.rope()
        self.assertEqual(self.call("land")["status"], "no_pending_landing")
        self.world.move_fall.assert_not_called()
        self.world.pos = self.landing
        self.assertEqual(self.call("status")["landing_pending"], 219270)
        self.assertEqual(self.call("land")["status"], "arrived")
        self.assertIsNone(self.call("status")["landing_pending"])
        self.world.gameobject_use.assert_not_called()

    def test_short_budget_leaves_drop_pending_and_correction_stops_it(self):
        self.rope()
        self.assertEqual(self.call("zip timeout=0.3")["status"], "landing_unconfirmed")
        self.world.move_fall.assert_not_called()
        self.world.pump.side_effect = lambda _: setattr(self.play, "pos_corrected", 1)
        self.assertEqual(self.call("land")["status"], "landing_interrupted")
        self.assertNotIn("landed", self.world.move_fall.call_args.kwargs)

    def test_transfer_rejects_a_net_entry(self):
        with self.assertRaises(ValueError):
            self.call("cross 216076")

    def test_invalid_input(self):
        for args in ("", "status 1", "climb 1", "climb foo", "zip 71331", "land 219270", "climb timeout=nan", "climb timeout=0"):
            with self.assertRaises(ValueError):
                self.call(args)
        self.world.gameobject_use.assert_not_called()
