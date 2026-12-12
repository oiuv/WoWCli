import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import gilneas_ship as ship, quest_ride


def deck(start, end):
    return start[2] - ship.TOP_Z if end[2] <= ship.TOP_Z <= start[2] else None


class GilneasRideTests(unittest.TestCase):
    def setUp(self):
        keeper = SimpleNamespace(entry=ship.HIPPOGRYPH, guid=2, alive=lambda: True, position=lambda: (1., 0., 3.))
        self.events = []
        self.play = SimpleNamespace(
            objs={2: keeper, 3: SimpleNamespace(entry=ship.TOBIAS), 4: SimpleNamespace(entry=ship.VEHICLE)},
            vehicle=False, vehicle_guid=None, vehicle_seat=None, pos_corrected=0, is_dead=lambda: False,
            flight=SimpleNamespace(airborne=False), quest_status=lambda _: "incomplete", face=Mock(),
            objects_of=lambda *_: [keeper], walk_to=Mock(return_value="ok"), teleport_arrival=None,
        )
        self.world = SimpleNamespace(
            play=self.play, map_id=654, pos=(0., 0., 3.), orientation=0., _mguid=lambda: 1, char_guid=1,
            on_transport=False, gossip_hello=Mock(), npc_say_lines=[], move_fall=Mock(), pump=Mock(),
            emit=lambda _, data: self.events.append(json.loads(data)["status"]),
        )

    def test_only_new_departure_lines_from_tobias_count(self):
        self.world.npc_say_lines = [(0., 3, "Time to go!"), (2., 2, "Time to go!"), (3., 3, "Wait here")]
        self.assertFalse(ship.departure_heard(self.world, 1.))
        self.world.npc_say_lines.append((4., 3, "该出发了！"))
        self.assertTrue(ship.departure_heard(self.world, 1.))

    def test_unverified_deck_does_not_start_the_ride(self):
        with patch.object(ship, "deck_hit", return_value=lambda *_: 100.):
            quest_ride.execute(self.world, ["26706"])
        self.assertEqual(self.events, ["collision_data_unavailable"])
        self.world.gossip_hello.assert_not_called()

    def test_signal_then_seat_then_fresh_ejection_and_fall(self):
        world, play = self.world, self.play
        now = 10.
        play.teleport_arrival = {"kind": "same_map", "map_id": 654, "position": ship.EJECTION}
        self.assertFalse(ship.ejected(world, play.teleport_arrival))

        def wait(check, timeout):
            nonlocal now
            if check():
                return True
            if not self.events:
                now += timeout
                return False
            if self.events[-1] == "waiting_for_signal":
                world.npc_say_lines.append((now, 3, "Time to go!"))
            elif self.events[-1] == "departure_signal":
                play.vehicle, play.vehicle_guid, play.vehicle_seat = True, 4, 0
            elif self.events[-1] == "boarded":
                play.vehicle = False
                world.pos = ship.EJECTION
                play.teleport_arrival = dict(play.teleport_arrival)
            return check()

        play._wait = wait
        world.move_fall.side_effect = lambda point, *_, **kw: setattr(world, "pos", point)
        with patch.object(ship, "deck_hit", return_value=deck), patch.object(quest_ride.time, "monotonic", lambda: now):
            quest_ride.execute(world, ["26706"])
        self.assertEqual(world.gossip_hello.call_count, 2)
        self.assertEqual(self.events, ["waiting_for_signal", "departure_signal", "boarded", "ejected", "arrived"])
        self.assertEqual(world.pos[2], ship.TOP_Z)
        self.assertTrue(world.move_fall.call_args.kwargs["landed"])

    def test_server_correction_cancels_the_fall(self):
        self.world.pos = ship.EJECTION
        self.world.pump.side_effect = lambda _: setattr(self.play, "pos_corrected", 1)
        self.assertEqual(ship.land(self.world, deck), "landing_interrupted")
        self.world.move_fall.assert_called_once()
        self.assertNotIn("landed", self.world.move_fall.call_args.kwargs)

    def test_upper_deck_is_separate_from_lower_levels_and_the_sea(self):
        self.play.nearest = Mock(return_value=SimpleNamespace(position=lambda: ship._ORIGIN))
        start = (*ship.EJECTION[:2], ship.TOP_Z)
        rope = (-1467.12, 3260.64, ship.TOP_Z)
        water = (*rope[:2], 0.26)
        blocked = (None, "deck_unreachable")
        with patch.object(ship, "deck_hit", return_value=deck):
            points, status = ship.path(self.play, start, rope, 0.5)
            self.assertEqual(status, "ok")
            self.assertEqual(points[-1], (*rope[:2], ship.TOP_Z + 0.5))
            self.assertEqual(ship.path(self.play, start, (*rope[:2], 128.5), 0.), blocked)
            self.assertEqual(ship.path(self.play, water, rope, 0.), blocked)
            self.assertIsNone(ship.path(self.play, water, (*start[:2], 0.26), 0.))
            self.play.nearest.return_value = None
            self.assertEqual(ship.path(self.play, start, rope, 0.), blocked)

    def test_upper_deck_requires_collision_and_a_clear_corridor(self):
        self.play.nearest = Mock(return_value=SimpleNamespace(position=lambda: ship._ORIGIN))
        start = (*ship.EJECTION[:2], ship.TOP_Z)
        for hit in (None, lambda *_: None, lambda a, b: deck(a, b) if a[:2] == b[:2] else 0.1):
            with patch.object(ship, "deck_hit", return_value=hit):
                self.assertEqual(ship.path(self.play, start, (-1474.67, 3255.41, ship.TOP_Z), 0.),
                                 (None, "deck_unreachable"))
