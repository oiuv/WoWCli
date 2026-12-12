import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import garalon


class GaralonTests(unittest.TestCase):
    def setUp(self):
        self.auras = {1: {}, 2: {}}
        self.carrier = SimpleNamespace(guid=1, kind="player", alive=lambda: True,
                                       position=lambda: (20, 0, 0))
        self.ally = SimpleNamespace(guid=2, kind="player", alive=lambda: True,
                                    position=lambda: (24, 0, 0))
        self.boss = SimpleNamespace(guid=8, position=lambda: (0, 0, 0), o=math.pi / 2, spline=None)
        self.play = SimpleNamespace(objs={1: self.carrier, 2: self.ally},
                                    nearest=lambda *args, **kwargs: self.boss,
                                    combat=SimpleNamespace(auras=self.auras), walk_to=Mock(), _wait=Mock(),
                                    pending_worldport=None, is_dead=lambda: False, vehicle=False,
                                    flight=SimpleNamespace(airborne=False), on_taxi=lambda: False)
        self.world = SimpleNamespace(play=self.play, char_guid=1, map_id=garalon.MAP_ID,
                                     pos=(20, 0, 0), on_transport=False,
                                     party=SimpleNamespace(group={"members": [{"guid": "2", "name": "Tala"}]}))

    def aura(self, guid, spell):
        self.auras[guid][spell] = (0, {"spell_id": spell})

    def test_leg_position_follows_actual_vehicle_seat_and_boss_turn(self):
        leg = SimpleNamespace(seated_transport=(8, 0), position=lambda: (0, 0, 0))
        x, y, z = garalon._leg_position(self.boss, leg)
        self.assertAlmostEqual(x, 12.5)
        self.assertAlmostEqual(y, 16.5)
        self.assertEqual(z, 0)

    def test_route_cannot_cross_crush_circle_even_with_safe_endpoints(self):
        self.play.nav_path = lambda a, b, **kwargs: ([a, b], "ok")
        self.assertEqual(garalon._clear_path(self.world, (-20, 0, 0), (20, 0, 0)),
                         (None, "crosses_body"))
        path, status = garalon._clear_path(self.world, (20, 0, 0), (22, 4, 0))
        self.assertIsNotNone(path)
        self.assertEqual(status, "ok")

    def test_handoff_requires_both_aura_changes(self):
        self.aura(1, garalon.PHEROMONES)

        def packets(condition, *_args, **_kwargs):
            self.auras[1].pop(garalon.PHEROMONES)
            self.assertFalse(condition())
            self.aura(2, garalon.PHEROMONES)
            self.assertTrue(condition())

        self.play._wait.side_effect = packets
        result = garalon._handoff(self.world, "tala", lambda: 8)
        self.assertEqual(result["status"], "handoff_confirmed")
        self.assertEqual((result["old_carrier_guid"], result["new_carrier_guid"]), ("1", "2"))
        self.play.walk_to.assert_not_called()

    def test_repair_requires_same_leg_to_be_attackable_and_lose_broken_aura(self):
        state = {"attackable": False}
        leg = SimpleNamespace(guid=3, position=lambda: (20, 0, 0), seated_transport=None,
                              attackable=lambda: state["attackable"], alive=lambda: True)
        self.play.objs[3] = leg
        self.play.objects_of = Mock(return_value=[leg])
        self.auras[3] = {}
        self.aura(3, garalon.BROKEN_LEG_VISUAL)

        def packets(condition, *_args, **_kwargs):
            state["attackable"] = True
            self.assertFalse(condition())
            self.auras[3].pop(garalon.BROKEN_LEG_VISUAL)
            self.assertTrue(condition())

        self.play._wait.side_effect = packets
        self.assertEqual(garalon._wait_repair(self.world, "3", lambda: 8)["status"], "leg_repaired")
