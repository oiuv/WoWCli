import math
import unittest
from collections import deque
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import tayak


class TayakTests(unittest.TestCase):
    def setUp(self):
        self.boss_guid = str((0xF13 << 52) | (tayak.BOSS << 32) | 42)
        self.instructor_guid = str((0xF13 << 52) | (64340 << 32) | 43)
        self.auras = {}
        self.ally = SimpleNamespace(kind="player", alive=lambda: True, position=lambda: (8.0, 0, 0))
        self.play = SimpleNamespace(objs={2: self.ally}, combat=SimpleNamespace(auras=self.auras),
                                    pending_worldport=None, is_dead=lambda: False, vehicle=False,
                                    flight=SimpleNamespace(airborne=False), on_taxi=lambda: False,
                                    nearest=Mock(return_value=None), walk_to=Mock(return_value="ok"),
                                    objects_of=Mock(return_value=[]), _wait=Mock())
        self.world = SimpleNamespace(play=self.play, char_guid=1, char_name="Neryth", map_id=tayak.MAP_ID,
                                     pos=(0, 0, 0), on_transport=False,
                                     party=SimpleNamespace(group={"members": [{"guid": "2", "name": "Harvane"}]}),
                                     combat_log=SimpleNamespace(sequence=9, events=deque()))

    def test_stack_waits_for_both_damage_receipts_after_command_start(self):
        self.auras[2] = {0: (1, {"spell_id": tayak.MARK, "caster_guid": self.boss_guid})}
        log = self.world.combat_log.events
        log.append({"sequence": 8, "type": "damage", "spell_id": tayak.STRIKE,
                    "source_guid": self.boss_guid, "target_guid": "2", "effective_amount": 10})

        def receive(condition, *_args, **_kwargs):
            if condition():
                return True
            log.append({"sequence": 10, "type": "damage", "spell_id": tayak.STRIKE,
                        "source_guid": self.boss_guid, "target_guid": "1", "effective_amount": 15})
            log.append({"sequence": 11, "type": "damage", "spell_id": tayak.STRIKE,
                        "source_guid": self.instructor_guid, "target_guid": "2", "effective_amount": 10})
            self.assertFalse(condition())
            log.append({"sequence": 12, "type": "damage", "spell_id": tayak.STRIKE,
                        "source_guid": self.boss_guid, "target_guid": "2", "effective_amount": 15})
            return condition()

        self.play._wait.side_effect = receive
        result = tayak._stack(self.world, lambda: 10)
        self.assertEqual(result["status"], "strike_shared")
        self.assertEqual(result["strike_hits"], {"1": 15, "2": 15})
        self.play.walk_to.assert_called_once()

    def test_instructor_mechanics_do_not_leak_into_boss_status(self):
        self.auras[2] = {i: (1, {"spell_id": spell, "caster_guid": self.instructor_guid})
                         for i, spell in enumerate((tayak.MARK, tayak.WIND_STEP, tayak.ASSAULT))}
        result = tayak._status(self.world, 0)
        self.assertIsNone(result["marked_guid"])
        self.assertFalse(result["party"][1]["wind_step_bleed"])
        self.assertEqual(result["party"][1]["overwhelming_assault"], 0)

    def test_wind_step_uses_self_applied_bleed(self):
        for caster in ("2", None):
            self.auras[2] = {0: (1, {"spell_id": tayak.WIND_STEP, "caster_guid": caster})}
            self.assertTrue(tayak._status(self.world, 0)["party"][1]["wind_step_bleed"])

    def test_route_rejects_tornado_intersecting_middle_of_segment(self):
        self.play.run_speed = lambda: 7
        self.play.nav_path = Mock(return_value=([(14., 0., 0.)], "ok"))
        tornado = SimpleNamespace(alive=lambda: True, position=lambda _time: (7., 0., 0.))
        self.play.objects_of.side_effect = lambda entry, kinds: [tornado] if entry == 63278 else []
        result = tayak._route(self.world, (0., 0., 0.), (14., 0., 0.), tayak.STORM_TORNADOES)
        self.assertEqual(result, (None, "tornado_on_route"))

    def test_storm_endpoint_waits_for_boss_to_approach_end_of_hall(self):
        boss = SimpleNamespace(position=lambda: (-2119., 282., 422.))
        self.assertIsNone(tayak._boss_end(boss))
        boss.position = lambda: (-2119., 188., 422.)
        self.assertEqual(tayak._boss_end(boss), (-2119.072, 184.985, 422.162))

    def test_storm_direction_survives_losing_sight_of_boss(self):
        winds = SimpleNamespace(guid=3, o=4.7)
        self.auras[3] = {0: (1, {"spell_id": tayak.GALE})}
        self.play.objects_of.side_effect = lambda entry, kinds: [winds] if entry == tayak.GALE_STALKER else []
        self.assertEqual(tayak._storm(self.world, None), (True, tayak._NORTH))
        winds.o = 1.5
        self.assertEqual(tayak._storm(self.world, None), (True, tayak._SOUTH))
        self.auras.clear()
        self.assertEqual(tayak._storm(self.world, None), (False, None))

    def test_storm_direction_uses_tornado_travel_when_winds_are_out_of_sight(self):
        spline = SimpleNamespace(pts=[(-2126, 366, 422), (-2126, 196, 422)],
                                 end_t=lambda: float("inf"))
        tornado = SimpleNamespace(alive=lambda: True, spline=spline)
        self.play.objects_of.side_effect = lambda entry, kinds: [tornado] if entry == 63278 else []
        self.assertEqual(tayak._storm(self.world, None), (True, tayak._NORTH))

    def test_cross_needs_active_boss_at_destination_despite_lingering_winds(self):
        winds = SimpleNamespace(guid=3, o=4.7)
        self.auras[3] = {0: (1, {"spell_id": tayak.GALE})}
        self.play.objects_of.side_effect = lambda entry, kinds: [winds] if entry == tayak.GALE_STALKER else []
        self.play.rooted = False
        self.world.pos = tayak._NORTH
        self.world.pump = Mock()
        self.assertEqual(tayak._cross(self.world, Mock(side_effect=[.3, .2, 0]))["status"], "cross_unconfirmed")
        boss = SimpleNamespace(guid=4, max_health=100, health=100, position=lambda: tayak._NORTH)
        self.play.nearest.return_value = boss
        self.assertEqual(tayak._cross(self.world, lambda: 1.)["status"], "storm_unobserved")
        boss.health = 16
        self.auras[4] = {0: (1, {"spell_id": tayak.STORM_DAMAGE})}
        self.assertEqual(tayak._cross(self.world, lambda: 1.)["status"], "storm_crossed")

    def test_expired_mark_does_not_block_spread(self):
        self.auras[2] = {0: (0, {"spell_id": tayak.MARK, "caster_guid": self.boss_guid, "remaining_ms": 0})}
        self.assertIsNone(tayak._mark(self.world))

    def test_into_oncoming_wind_changes_lane_before_contact(self):
        spline = SimpleNamespace(pts=[(-2119., 198., 421.), (-2119., 366., 421.)],
                                 end_t=lambda: 18., t0=0.)
        wind = SimpleNamespace(spline=spline, position=lambda t: (-2119., 198. + 9.45 * t, 421.))
        point = (-2119., 305., 421.)
        for tick in range(12):
            now = 10. + tick * tayak._STEP_SECONDS
            point = tayak._storm_step(point, tayak._SOUTH, 7., [wind], 5.7, now) or point
            for offset in (.25, .35, .45):
                self.assertGreater(math.dist(point, wind.position(now + offset)), 5.)
        self.assertLess(point[1], 305.)

    def test_cross_closes_in_laterally_at_end_of_corridor(self):
        for end in (tayak._NORTH, tayak._SOUTH):
            point = (end[0] - 8., end[1], end[2])
            step = tayak._storm_step(point, end, 7., [], 5.7, 10.)
            self.assertLess(math.dist(step, end), 7.)

    def test_unreleased_transition_vehicle_is_not_a_tornado_capture(self):
        self.play.vehicle = True
        self.play.vehicle_guid = 3
        self.play.objs[3] = SimpleNamespace(entry=63567)
        result = tayak._cross(self.world, lambda: 30.)
        self.assertEqual(result["status"], "vehicle_release_unconfirmed")
        self.assertEqual(result["vehicle_entry"], 63567)
        self.assertEqual(result["tornado_captures"], 0)
