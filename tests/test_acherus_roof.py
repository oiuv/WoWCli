from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli.gameplay import acherus_roof as roof
from wowcli.gameplay import flight_journey, flight_route, travel


WINGS = [(2472.67, -5530.10, 420.642), (2397.37, -5581.06, 420.643),
         (2522.45, -5605.7, 420.642), (2448.02, -5655.82, 420.643)]


class AcherusRoofTests(unittest.TestCase):
    def setUp(self):
        self.play = Mock(pending_worldport=None, spellbook_seen=True, known_spells={32235})
        self.play.ground_speed.return_value = 7.
        self.world = SimpleNamespace(play=self.play, pos=WINGS[0], map_id=0, client_catalog=Mock())
        self.world.client_catalog.known_mount_spells.return_value = [{"spell_id": 32235}]
        self.flight = Mock(airborne=False)
        self.flight.available.return_value = True
        self.flight._readiness.return_value = None
        self.flight._follow_plan.return_value = "landed"
        self.play.nav_path.return_value = ([self.world.pos, roof.BALCONY], "ok")
        self.goal = roof.ROOF[:2]
        self.observe = Mock(return_value={"mounted": False, "on_taxi": False})
        self.plan = {"status": "planned", "waypoints": [(*self.goal, 580.0), roof.ROOF]}
        patcher = patch.object(flight_route, "plan_flight", side_effect=lambda *a, **kw: self.plan.copy())
        self.planner = patcher.start()
        self.addCleanup(patcher.stop)

    def follow(self, spell=32235):
        return flight_journey.follow(self.world, self.flight, 0, self.goal, spell, travel.TravelDeadline(90),
                                     self.observe, Mock(), Mock())

    def test_all_wings_but_not_starter_zone_hall_other_destinations_or_flight(self):
        for point in WINGS:
            self.world.pos = point
            self.assertTrue(roof.applies(self.world, self.goal, False))
        self.assertFalse(roof.applies(self.world, (2499, -5500), False))
        self.assertFalse(roof.applies(self.world, self.goal, True))
        self.world.map_id = 609
        self.assertFalse(roof.applies(self.world, self.goal, False))
        self.world.map_id = 0
        for point in (roof.BALCONY, roof.ROOF, (2402.15, -5633.74, 377.021)):
            self.world.pos = point
            self.assertFalse(roof.applies(self.world, self.goal, False))

    def test_preflight_needs_full_path_collision_and_the_right_roof(self):
        self.assertEqual(roof.preview(self.world, self.goal, Mock(), None)["status"], "collision_data_unavailable")
        for endpoint, status in [(roof.BALCONY, "partial"), ((2396, -5644, 377), "ok")]:
            self.play.nav_path.return_value = ([self.world.pos, endpoint], status)
            self.assertEqual(self.follow()["status"], "launch_unreachable")
        self.play.nav_path.return_value = ([self.world.pos, roof.BALCONY], "ok")
        self.plan["waypoints"][-1] = (*self.goal, 420)
        self.assertEqual(self.follow()["status"], "landing_unavailable")
        self.play.walk_to.assert_not_called()
        self.flight._follow_plan.assert_not_called()

    def test_missing_mount_and_same_map_transfer_prevent_takeoff(self):
        for spell in (None, 777):
            self.assertEqual(self.follow(spell)["status"], "not_mounted")
        self.play.walk_to.assert_not_called()
        self.play.walk_to.return_value = "transfer"
        with patch.object(flight_journey.mounts, "summon") as summon:
            self.assertEqual(self.follow()["status"], "unexpected_arrival")
            summon.assert_not_called()
        self.flight._follow_plan.assert_not_called()

    def test_walk_before_summoning_then_replan_from_actual_position(self):
        actual = (2396.06, -5644.05, 421.551)

        def walk(goal, *args, **kw):
            self.assertEqual(goal(), roof.BALCONY)
            self.assertTrue(kw["require_path"] and kw["stop_on_transfer"])
            self.world.pos = actual
            return "ok"

        def summon(world, spell, observe, timeout):
            self.assertEqual(world.pos, actual)
            self.observe.return_value = {"mounted": True}
            return {"status": "mounted"}

        self.play.walk_to.side_effect = walk
        with patch.object(flight_journey.mounts, "summon", side_effect=summon):
            result = self.follow()
        self.assertEqual(result["status"], "landed")
        self.assertEqual(result["ground_start"], WINGS[0])
        self.assertEqual(result["ground_takeoff"], actual)
        self.assertEqual(self.planner.call_args.args[2], actual)
        self.play.nav_path.assert_called_once_with(WINGS[0], roof.BALCONY, allow_partial=False)
        self.flight._follow_plan.assert_called_once()
