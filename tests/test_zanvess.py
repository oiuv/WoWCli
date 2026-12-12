import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import high_seas, zanvess


class ZanvessTests(unittest.TestCase):
    def setUp(self):
        self.events = []
        self.world = SimpleNamespace(
            char_guid=10, map_id=1050, pos=(-1437., 3934., 6.5), on_transport=False,
            _mguid=lambda: 10, spellclick=Mock(),
            emit=lambda event, data: self.events.append((event, json.loads(data))),
        )
        self.play = self.world.play = SimpleNamespace(
            vehicle=False, vehicle_guid=None, vehicle_seat=None, vehicle_control_guid=None,
            me=lambda: True, is_dead=lambda: False, on_taxi=lambda: False, control_bar=None,
            flight=SimpleNamespace(airborne=False), rooted=False, own_spline=None, pending_worldport=None,
            objs={}, face=Mock(), walk_to=Mock(side_effect=self.walk), _wait=Mock(side_effect=self.wait),
            nav_path=lambda a, b, allow_partial: (None, "nopath") if b == self.near.position() else ([a, b], "ok"),
            objects_of=lambda entry, kinds: [o for o in self.play.objs.values() if o.entry == entry],
        )
        self.near = self.aircraft(31, (-1424., 3948., 5.8))
        self.far = self.aircraft(32, (-1409., 3923., 11.))
        self.seat = 0
        self.destination = (-1741., 4570., 118.87)

    def aircraft(self, guid, point, entry=67275):
        unit = SimpleNamespace(guid=guid, entry=entry, kind="unit", seated_transport=None, spline=None,
                               npc_flags=0x1000000, unit_flags=0, alive=lambda: True, position=lambda: point)
        self.play.objs[guid] = unit
        return unit

    def walk(self, goal, *args, **kwargs):
        self.assertTrue(kwargs["require_path"])
        self.assertFalse(kwargs["allow_ground_links"])
        self.world.pos = goal()
        return "ok"

    def wait(self, check, timeout, step):
        if not self.play.vehicle:
            self.play.vehicle = True
            self.aircraft(41, self.world.pos, self.far.entry)
            self.play.vehicle_guid = self.play.vehicle_control_guid = 41
            self.play.vehicle_seat = self.seat
        else:
            self.world.pos = self.destination
        return check()

    def call(self, args):
        cli.run_verb(self.world, None, "zanvess " + args)
        event, data = self.events[-1]
        self.assertEqual(event, "zanvess_result")
        return data

    def test_read_only_status_skips_occupied_aircraft_and_marks_incomplete_routes(self):
        self.aircraft(40, self.world.pos)
        self.aircraft(51, self.world.pos, 68831).seated_transport = (40, 2)
        rows = self.call("status")["aircraft"]
        self.assertEqual([(r["guid"], r["reachable"]) for r in rows], [("31", False), ("32", True)])
        self.world.spellclick.assert_not_called()
        self.play.walk_to.assert_not_called()

    def test_flight_to_first_patrol_tracks_summoned_vehicle(self):
        result = self.call("board")
        self.world.spellclick.assert_called_once_with(32)
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(result["patrol"], "quarry")
        self.assertEqual(result["vehicle"]["vehicle_guid"], "41")
        self.assertEqual(self.events[-2][1]["status"], "boarded")
        self.assertEqual(self.call("board")["status"], "movement_unavailable")
        self.world.spellclick.assert_called_once()

    def test_specific_guid_does_not_silently_switch_aircraft(self):
        self.assertEqual(self.call("board 31")["status"], "deck_unreachable")
        self.assertEqual(self.call("board 55")["status"], "aircraft_unavailable")
        self.world.spellclick.assert_not_called()
        self.far.entry = 68849
        self.assertEqual(self.call("board 32")["status"], "arrived")
        self.world.spellclick.assert_called_once_with(32)

    def test_wrong_seat_or_unfinished_flight_cannot_confirm_arrival(self):
        self.seat = 2
        self.assertEqual(self.call("board")["status"], "boarding_unconfirmed")
        self.assertNotIn("zanvess_progress", [event for event, _ in self.events])

    def test_timeout_in_flight_preserves_the_vehicle(self):
        self.destination = (-1797., 4425., 62.)
        result = self.call("board timeout=9")
        self.assertEqual(result["status"], "flight_pending")
        self.assertIsNone(result["patrol"])
        self.assertTrue(self.play.vehicle)
        self.world.pos = zanvess.PATROLS["quarry"]
        self.assertEqual(self.call("status")["patrol"], "quarry")

    def test_wait_observes_patrol_change_without_boarding_again(self):
        self.call("board")
        for name, point in (("stones", (-1697., 4878., 142.73)), ("pits", (-1250., 4890., 127.2))):
            with self.subTest(patrol=name):
                self.destination = point
                result = self.call("wait " + name)
                self.assertEqual((result["status"], result["destination"], result["patrol"]),
                                 ("arrived", name, name))
                self.assertEqual(self.call("status")["patrol"], name)
        self.world.spellclick.assert_called_once_with(32)

    def test_wait_reports_a_different_patrol_and_can_resume_after_timeout(self):
        self.call("board")
        result = self.call("wait pits timeout=2")
        self.assertEqual((result["status"], result["patrol"]), ("flight_pending", "quarry"))
        self.destination = (-1249., 4864., 63.)
        self.assertIsNone(self.call("wait pits timeout=1")["patrol"])
        self.destination = zanvess.PATROLS["pits"]
        self.assertEqual(self.call("wait pits")["status"], "arrived")

    def test_wait_rejects_missing_or_changed_aircraft(self):
        self.assertEqual(self.call("wait stones")["status"], "not_piloting")
        self.call("board")

        def changed(check, timeout, step):
            self.aircraft(79, self.world.pos)
            self.play.vehicle_control_guid = self.play.vehicle_guid = 79
            self.world.pos = zanvess.PATROLS["stones"]
            return check()

        self.play._wait.side_effect = changed
        self.assertEqual(self.call("wait stones")["status"], "flight_interrupted")

    def exit_over_shore(self, point):
        self.call("board")
        self.play.pos_corrected = 0
        self.world.orientation = .5
        self.world.pump = Mock()
        self.world.move_fall = Mock(side_effect=lambda p, *a, **kw: setattr(self.world, "pos", p))

        def release(check, timeout, step):
            self.assertFalse(check())
            self.play.vehicle = False
            self.play.vehicle_control_guid = self.play.vehicle_guid = self.play.vehicle_seat = None
            self.world.pos = point
            return check()

        self.play._wait.side_effect = release

    def test_land_waits_for_exit_then_descends_at_the_actual_release_point(self):
        self.exit_over_shore((-981., 4294.31, 12.17))
        with patch.object(zanvess.nav, "default_data_dir", return_value="data"), \
                patch.object(zanvess.water, "ground_at", return_value=-.78) as height:
            result = self.call("land")
        height.assert_called_once_with("data", 1050, -981., 4294.31)
        self.assertEqual((result["vehicle_guid"], result["status"]), ("41", "arrived"))
        self.assertEqual(result["position"], [-981., 4294.31, -.78])
        self.assertFalse(result["landing_pending"])
        self.assertTrue(self.world.move_fall.call_args.kwargs["landed"])
        self.assertEqual(self.call("land")["status"], "no_pending_landing")
        self.world.spellclick.assert_called_once_with(32)

    def test_land_can_resume_before_and_after_release(self):
        self.exit_over_shore(zanvess.BEACH_EXIT)
        with patch.object(self.play, "_wait", side_effect=lambda cond, *a, **kw: cond()):
            result = self.call("land timeout=1")
        self.assertEqual(result["status"], "flight_pending")
        self.assertTrue(self.play.vehicle)
        with patch.object(zanvess.nav, "default_data_dir", return_value="data"), \
                patch.object(zanvess.water, "ground_at", return_value=-.4):
            self.assertEqual(self.call("land timeout=.1")["status"], "landing_unconfirmed")
            self.world.move_fall.assert_not_called()
            self.assertTrue(self.call("status")["landing_pending"])
            self.assertEqual(self.call("land")["status"], "arrived")

    def test_land_rejects_wrong_exit_busy_player_and_unconfirmed_terrain(self):
        self.assertEqual(self.call("land")["status"], "no_pending_landing")
        self.exit_over_shore((-987., 4265., 12.17))
        self.assertEqual(self.call("land")["status"], "flight_interrupted")
        self.world.pos = zanvess.BEACH_EXIT
        self.play.rooted = True
        self.assertEqual(self.call("land")["status"], "movement_unavailable")
        self.play.rooted = False
        with patch.object(zanvess.nav, "default_data_dir", return_value="data"):
            for ground in (None, -20., 5., float("nan")):
                with self.subTest(ground=ground), patch.object(zanvess.water, "ground_at", return_value=ground):
                    self.assertEqual(self.call("land")["status"], "terrain_unavailable")
        self.world.move_fall.assert_not_called()

    def test_disappearing_aircraft_stops_the_approach(self):
        self.play.walk_to.side_effect = lambda *args, **kwargs: self.play.objs.pop(32) and "ok"
        self.assertEqual(self.call("board")["status"], "aircraft_unavailable")
        self.world.spellclick.assert_not_called()

    def test_unavailable_and_invalid_requests(self):
        self.world.map_id = 0
        self.assertEqual(self.call("status")["status"], "outside_scenario")
        for text in ("", "board 0", "board 1 2", "board timeout=nan", "board timeout=0", "status 1",
                     "wait", "wait deck", "wait pits timeout=0", "land pits", "land timeout=inf"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.call(text)
        self.world.spellclick.assert_not_called()

    def test_scenario_script_budgets_include_the_whole_ride(self):
        args = SimpleNamespace(hold=0)
        steps = ["high-seas zip 216074", "zanvess board", "zanvess wait stones",
                 "zanvess board 32 timeout=120", "zanvess land"]
        expected = 60. + len(steps) * 4. + high_seas.ZIP_TIMEOUT + zanvess.BOARD_TIMEOUT
        expected += 2 * zanvess.WAIT_TIMEOUT + 120.
        self.assertEqual(cli._session_budget(args, steps), expected)
