import json
import math
from types import SimpleNamespace
import time
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import airships as ships, mounts, transport_ride, transports
from wowcli.transport_data import Dock, AIRSHIPS, PathNode, Route


GUID = 0x1FC000000000001A


class AirshipTests(unittest.TestCase):
    def setUp(self):
        self.ship = AIRSHIPS[192242]
        dock = Dock(PathNode(5, 571, (7000., 1500., 645.), 2, 5), 0, 5000, 0)
        track = SimpleNamespace(pose=lambda t: ((7000., 1500. + t / 500, 645.), 0))
        self.route = Route(26, 192242, "The Skybreaker", "", 8254, 1048702, (dock,), track=track)
        go = SimpleNamespace(kind="go", entry=192242, guid=GUID, pos=dock.node.position,
                             transport_progress=(0, time.monotonic()))
        play = SimpleNamespace(objs={GUID: go}, pending_worldport=None, is_dead=lambda: False, on_taxi=lambda: False,
                               vehicle=False, rooted=False, pos_corrected=0, me=lambda: SimpleNamespace(unit_flags=0),
                               flight=SimpleNamespace(speed=26.6, authorized=True, airborne=True, available=lambda w: True))
        self.world = SimpleNamespace(play=play, char_race=1, map_id=571, char_guid=1, _mguid=lambda: 1,
                                     pos=(7013., 1500., 800.), client_catalog=SimpleNamespace(transport_routes=[self.route]),
                                     on_transport=False, transport_guid=None, transport_local=None, emit=Mock())

    def test_schedule_exposes_the_npc_but_no_walkable_docks(self):
        info, = transports.snapshot(self.world, [self.route])
        self.assertEqual((info["required_faction"], info["onboard_npcs"]), ("alliance", [30344]))
        self.assertEqual(info["boarding_method"], "flying_mount")
        self.assertIn("estimated_position", info["observation"])
        self.assertFalse(list(transport_ride.ride_legs([self.route])))
        self.assertGreater(transport_ride.script_budget(self.world.client_catalog, "192242", "depart"), 0)

    def test_deepholm_supports_both_factions_and_has_no_dock(self):
        from dataclasses import replace
        self.world.map_id = 646
        ship = AIRSHIPS[204018]
        route = replace(self.route, entry=204018, docks=(), patrol_map=646,
                        track=SimpleNamespace(pose=self.route.track.pose, map_at=lambda _: 646))
        self.world.client_catalog.transport_routes = [route]
        self.world.play.objs[GUID].entry = route.entry
        info, = transports.snapshot(self.world, [route])
        self.assertNotIn("required_faction", info)
        self.assertEqual((info["onboard_npcs"], info["cruise_z"]), ([42684, 43082], 565))
        self.assertTrue(info["continuous"])
        self.assertEqual(info["docks"], [])
        self.assertEqual(ship.map_id, 646)
        self.assertFalse(list(transport_ride.ride_legs([route])))

        def status(selector):
            transport_ride.execute(self.world, ["204018", selector])
            return json.loads(self.world.emit.call_args.kwargs["data"])["status"]

        for race in (1, 2):
            self.world.char_race = race
            self.assertEqual(status("npc=42684"), "not_mounted")
            self.assertEqual(status("board"), "not_mounted")
        self.assertEqual(status("npc=30344"), "npc_route_unavailable")
        self.assertEqual(status("dock=1"), "no_scheduled_docks")
        self.assertEqual(status("depart"), "passenger_unconfirmed")
        self.assertGreater(transport_ride.script_budget(self.world.client_catalog, "204018", "board"), 0)
        self.world.map_id = 571
        self.assertEqual(status("board"), "transport_route_unavailable")

    def test_deck_selection_uses_height_at_the_cabin_and_in_the_doorway(self):
        ship = AIRSHIPS[204018]
        self.assertEqual(ship.deck_at((47., 9., 40.)).npc, 42684)
        self.assertEqual(ship.deck_at((29., 8., 23.)).npc, 43082)
        self.assertEqual(ship.deck_at((35., 0., 23.6)).npc, 43082)

    def test_check_both_sides_of_the_cabin_ramp_before_moving(self):
        visit = self.visit_on_deck((13., 0., 20.79))
        from dataclasses import replace
        cabin = AIRSHIPS[204018].decks[1]
        visit.deck = replace(cabin, turns=cabin.turns[:1])
        point = (28.9, 7.9, 23.37)
        first, last = [visit.deck.turns[0]], [(30.2, 6.2, 23.3)]
        with patch.object(ships.deck, "supported_path", side_effect=[None, first, None]), \
                patch.object(ships.deck, "walk") as walk:
            self.assertEqual(visit.walk(point, 2.2), "deck_path_unavailable")
            walk.assert_not_called()
        with patch.object(ships.deck, "supported_path", side_effect=[None, first, last]), \
                patch.object(ships.deck, "walk", return_value=None) as walk:
            self.assertIsNone(visit.walk(point, 2.2))
            self.assertEqual([c.args[1] for c in walk.call_args_list], [first, last])
        with patch.object(ships.deck, "supported_path", side_effect=[None, first, last]), \
                patch.object(ships.deck, "walk", return_value="movement_locked") as walk:
            self.assertEqual(visit.walk(point, 2.2), "movement_locked")
            self.assertEqual(walk.call_count, 1)

    def test_deck_walk_finds_the_ramp_then_open_deck_in_either_direction(self):
        a, ramp, landing, b = [(x, 0., 20.) for x in (0., 10., 20., 30.)]

        def link(hit, start, end, stop_range=0):
            return [end] if math.dist(start, end) == 10 else None

        with patch.object(ships.deck, "supported_path", side_effect=link):
            walk = ships.deck.walking_segments
            self.assertEqual(walk(None, a, b, 1., (landing, ramp)), ([ramp], [landing], [b]))
            self.assertEqual(walk(None, b, a, 1., (landing, ramp)), ([landing], [ramp], [a]))
            self.assertIsNone(walk(None, a, b, 1., (ramp,)))

    def test_interaction_rechecks_deck_target_and_skips_a_different_ship(self):
        self.visit_on_deck((13., 0., 20.79))
        rope = SimpleNamespace(guid=4, entry=204279, deck_attachment=(GUID, (3., 18., 20., 0.)))
        self.world.play.objs[4] = rope
        self.world.play.objects_of = lambda *_: [rope]

        def approach():
            return ships.approach(self.world, rope.entry, ("go",), 3, 60, None, set())

        with patch.object(ships.flight_route, "model_data", return_value=Mock()), \
                patch.object(ships.Visit, "walk", return_value=None) as walk:
            with self.assertRaisesRegex(ValueError, "onboard_target_unavailable"):
                approach()
            walk.assert_called_once_with((3., 18., 20.), 2.2)
            self.world.transport_local = (3., 16., 20., 0.)
            self.assertIs(approach(), rope)
            self.assertEqual(ships.deck.interaction_distance(self.world, rope), 2.)
            rope.deck_attachment = (GUID + 1, (3., 18., 20., 0.))
            walk.reset_mock()
            with self.assertRaisesRegex(ValueError, "onboard_target_unavailable"):
                approach()
            walk.assert_not_called()

    def test_board_does_not_start_an_npc_visit(self):
        self.visit_on_deck(self.ship.decks[0].landing)
        with patch.object(ships.flight_route, "model_data", return_value=Mock()), \
                patch.object(ships, "_open_deck", return_value=True), patch.object(ships.Visit, "npc") as npc:
            transport_ride.execute(self.world, ["192242", "board"])
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"])["status"], "boarded")
        npc.assert_not_called()

    def test_only_the_correct_ship_and_faction_can_be_approached(self):
        def status(selector="npc=30344"):
            transport_ride.execute(self.world, ["192242", selector])
            return json.loads(self.world.emit.call_args.kwargs["data"])["status"]

        self.assertEqual(status("npc=30824"), "npc_route_unavailable")
        self.assertEqual(status("depart"), "passenger_unconfirmed")
        self.assertEqual(status(), "not_mounted")
        self.world.char_race = 2
        self.assertEqual(status(), "wrong_faction")
        self.world.char_race = 1
        self.world.play.me = lambda: SimpleNamespace(unit_flags=mounts.UNIT_FLAG_MOUNT)
        self.world.play.flight.authorized = False
        self.assertEqual(status(), "flight_unavailable")
        self.world.play.objs.clear()
        self.assertEqual(status(), "transport_unobserved")

    def visit_on_deck(self, point):
        self.world.on_transport = True
        self.world.transport_guid = GUID
        self.world.transport_local = (*point, 0)
        self.world.leave_transport_natural = Mock()
        return ships.Visit(self.world, self.route, GUID, Mock(), time.monotonic() + 60)

    def test_visiting_an_npc_twice_handles_the_height_of_the_deck(self):
        visit = self.visit_on_deck((41.47, 0., 25.19))
        captain = SimpleNamespace(guid=77, deck_attachment=(GUID, (43.67, 0., 25.13, 0)), alive=lambda: True)
        self.world.play.objects_of = lambda *_: [captain]
        self.world.play._wait = lambda ready, _: ready()
        with patch.object(visit, "walk") as walk:
            self.assertEqual(visit.npc(), {"status": "arrived", "npc_guid": "77"})
            walk.assert_not_called()

    def test_unmounted_rider_walks_back_to_open_deck_before_retrying(self):
        visit = self.visit_on_deck((41.47, 0., 25.19))
        with patch.object(visit, "walk", return_value=None) as walk:
            self.assertEqual(visit.depart(), "not_mounted")
            walk.assert_called_once_with(self.ship.decks[0].landing, 0.15)
        self.world.leave_transport_natural.assert_not_called()

    def test_short_departure_keeps_passenger_aboard(self):
        visit = self.visit_on_deck((13.15, 0., 20.81))
        visit.deadline = time.monotonic() + 3
        self.world.play.me = lambda: SimpleNamespace(unit_flags=mounts.UNIT_FLAG_MOUNT)
        self.assertEqual(visit.depart(), "insufficient_time_for_voyage")
        self.world.leave_transport_natural.assert_not_called()

    def test_flight_status_projects_the_passenger_while_on_deck(self):
        from wowcli.gameplay.flying_mount import Flight
        self.visit_on_deck(self.ship.decks[0].landing)
        snapshot = Flight().snapshot(self.world, lambda: {"mounted": False})
        self.assertEqual(snapshot["deck_position"], self.ship.decks[0].landing)
        self.assertEqual(snapshot["position_source"], "transport_estimate")
        self.assertAlmostEqual(snapshot["position"][2], 645. + self.ship.decks[0].landing[2])

    def test_predicts_the_rotating_deck_offset_at_arrival(self):
        track = SimpleNamespace(pose=lambda t: ((0, t / 500, 650.), math.pi / 2))
        goal = ships._intercept(track, 0, (10, 0, 20), (0, -90, 950), 22)
        self.assertAlmostEqual(goal[0], 0, places=5)
        self.assertAlmostEqual(goal[1], 20, places=2)
        self.assertEqual(goal[2], 950)

    def test_approach_keeps_airborne_speed_and_rejects_lost_contact(self):
        base = (100., 200., 950.)
        target = (103., 200., 725.)
        point = ships._follow(base, target, 5.)
        self.assertEqual(point, (103., 200., 946.))
        self.assertEqual(math.dist(base, point), 5)
        self.assertIsNone(ships._follow(base, target, 2))
        self.assertEqual(ships._follow(point, base, 6), base)

    def test_deck_checks_both_floor_and_clear_space_above(self):
        point = self.ship.decks[0].landing
        self.assertTrue(ships._open_deck(lambda a, b: a[2] - point[2], point))
        self.assertFalse(ships._open_deck(lambda a, b: None, point))
        self.assertFalse(ships._open_deck(lambda a, b: a[2] - point[2] - (5 if a[1] > 0 else 0), point))

    def test_only_new_same_ship_teleport_at_loop_origin_can_continue_a_walk(self):
        from dataclasses import replace
        self.route = replace(self.route, entry=204018, docks=(), patrol_map=646)
        self.world.map_id = 646
        play = self.world.play
        visit = self.visit_on_deck((14., 0., 20.))
        play.pos_corrected = 1
        arrival = dict(kind="same_map", transport_guid=GUID, map_id=646, position=(7014., 1500., 665.))
        for change in ({"transport_guid": GUID + 1}, {"map_id": 571}, {"kind": "cross_map"},
                       {"position": (7014., 1505., 665.)}):
            play.teleport_arrival = dict(arrival, **change)
            self.assertEqual(visit.blocked(), "character_unavailable")
        play.teleport_arrival = arrival
        self.assertIsNone(visit.blocked())
        self.assertEqual(visit.correction, 1)
        play.pos_corrected = 2
        self.assertEqual(visit.blocked(), "character_unavailable")

    def test_position_correction_during_descent_does_not_attach(self):
        visit = ships.Visit(self.world, self.route, GUID, Mock(), time.monotonic() + 5)
        self.world.pump = lambda _: setattr(self.world.play, "pos_corrected", 1)
        self.world.board_natural = Mock()
        with patch.object(visit, "cruise", return_value=None):
            self.assertEqual(visit.board(), "character_unavailable")
        self.world.board_natural.assert_not_called()
