import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import TrackedObject
from wowcli.gameplay import feng, spell_areas


class FengTests(unittest.TestCase):
    def setUp(self):
        self.auras = {}
        self.play = SimpleNamespace(objs={}, combat=SimpleNamespace(auras=self.auras), face=Mock())
        self.world = SimpleNamespace(play=self.play, char_guid=5, group_members={"Harvane": 7}, casts=Mock())

    def test_reflect_only_uses_a_reported_copy(self):
        boss = SimpleNamespace(guid=47, kind="unit", alive=lambda: True, attackable=lambda: True,
                               position=lambda: (1, 2, 3))
        self.play.nearest = Mock(return_value=boss)
        self.assertEqual(feng._reflect(self.world, None, lambda: 9), {"status": "reversal_unavailable"})
        self.world.casts.run.assert_not_called()

        self.auras[5] = {1: (0, {"spell_id": 132297})}
        self.world.casts.run.return_value = {"status": "executed"}
        result = feng._reflect(self.world, None, lambda: 9)
        self.assertEqual((result["status"], result["spell_name"]), ("reflected", "lightning_lash"))
        self.world.casts.run.assert_called_once_with(self.world, 132293, 47, 8)

    def test_barrier_trace_filters_out_other_casters(self):
        for guid, caster in ((93, 5), (94, 7)):
            obj = TrackedObject(guid, 8)
            obj.fields[spell_areas.SPELL_ID] = feng.BARRIER
            obj.fields[spell_areas.CASTER] = caster
            obj.pos = (1, 2, 3)
            self.play.objs[guid] = obj
        self.assertEqual(feng._barriers(self.world), {"93": (1, 2, 3)})

    def test_shroud_rejects_a_visible_character_outside_the_group(self):
        self.auras[5] = {1: (0, {"spell_id": feng.SHROUD_BUTTON})}
        self.play.objs[9] = SimpleNamespace(alive=lambda: True, position=lambda: (1, 2, 3))
        self.assertEqual(feng._shroud(self.world, 9, lambda: 9), {"status": "ally_unavailable"})
        self.world.casts.run.assert_not_called()
