import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import emperor


class EmperorTests(unittest.TestCase):
    def setUp(self):
        self.auras = {}
        self.boss = SimpleNamespace(guid=9, entry=emperor.BOSSES["qin"], position=lambda: (0, 0, 0),
                                    alive=lambda: True, attackable=lambda: True)
        self.play = SimpleNamespace(
            objs={self.boss.guid: self.boss}, nearest=Mock(return_value=self.boss),
            combat=SimpleNamespace(auras=self.auras), face=Mock(),
            nav_path=lambda start, finish, **kwargs: ([start, finish], "ok"),
        )
        self.world = SimpleNamespace(map_id=emperor.MAP_ID, char_guid=1, pos=(10, 0, 0),
                                     play=self.play, casts=Mock(), emperor_observations=emperor.Observations())

    def test_stomp_landing_escapes_damage_and_stays_in_credit_range(self):
        warning = {"kind": "stomp", "origin": self.boss.position(), "heading": None}
        point = emperor._landing(self.world, warning, None)
        radius = math.dist(point[:2], warning["origin"][:2])
        self.assertGreater(radius, 12)
        self.assertLess(radius, 16)
        self.assertFalse(emperor._safe(self.world.pos, warning))

    def test_arc_heading_wrap_and_different_origins(self):
        warning = {"kind": "right", "origin": self.boss.position(), "heading": math.tau - 0.05}
        self.assertFalse(emperor._safe((10, 0, 0), warning))
        self.assertTrue(emperor._safe((-10, 0, 0), warning))

    def test_stomp_cast_start_and_go_update_the_same_boss(self):
        cast = {"caster_guid": "9", "spell_id": emperor.STOMP, "cast_time_ms": 2000, "cast_sequence": 1}
        observations = self.world.emperor_observations
        observations.observe_start(self.world, cast)
        self.assertEqual(emperor._warning(self.world, self.boss)["kind"], "stomp")
        observations.observe_spell(self.world, cast)
        self.assertIsNone(emperor._warning(self.world, self.boss))

    def test_strike_requires_the_aura_and_named_boss_hit(self):
        self.assertEqual(emperor._strike(self.world, "qin", lambda: 6), {"status": "strike_unavailable"})
        self.world.casts.run.assert_not_called()
        self.auras[1] = {1: (0, {"spell_id": emperor.STRIKE_AURA})}
        self.world.casts.run.return_value = {"status": "executed", "hits": ["9"]}
        self.assertEqual(emperor._strike(self.world, "qin", lambda: 6)["status"], "strike_landed")
        self.world.casts.run.assert_called_once_with(self.world, emperor.STRIKE, 9, 4.0)
