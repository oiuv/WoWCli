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

    def test_transfer_rejects_a_net_entry(self):
        with self.assertRaises(ValueError):
            self.call("cross 216076")

    def test_invalid_input(self):
        for args in ("", "status 1", "climb 1", "climb foo", "climb timeout=nan", "climb timeout=0"):
            with self.assertRaises(ValueError):
                self.call(args)
        self.world.gameobject_use.assert_not_called()
