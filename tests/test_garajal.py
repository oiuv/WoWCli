import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import garajal


class GarajalTests(unittest.TestCase):
    def setUp(self):
        self.auras = {5: {}}
        play = SimpleNamespace(combat=SimpleNamespace(auras=self.auras), objs={}, nearest=Mock(return_value=None),
                               pending_worldport=None, is_dead=lambda: False, vehicle=False,
                               flight=SimpleNamespace(airborne=False), on_taxi=lambda: False, _wait=Mock())
        self.world = SimpleNamespace(play=play, char_guid=5, map_id=garajal.MAP_ID, pos=(1, 2, 3),
                                     on_transport=False, casts=Mock())

    def apply(self, *spells):
        self.auras[5] = {i: (0, {"spell_id": spell}) for i, spell in enumerate(spells)}

    def test_unsafe_totem_conditions_block_before_movement_or_cast(self):
        for spell, status in ((garajal.VOODOO, "voodoo_doll"), (garajal.FRAIL_SOUL, "frail_soul")):
            with self.subTest(spell=spell):
                self.apply(spell)
                self.assertEqual(garajal._enter(self.world, 20271, None, lambda: 8), {"status": status})
        self.world.play._wait.assert_not_called()
        self.world.casts.run.assert_not_called()

    def test_return_needs_the_grant_and_both_crossing_auras_to_clear(self):
        self.apply(garajal.CROSSOVER, garajal.THREAD)
        self.assertEqual(garajal._return(self.world, lambda: 8), {"status": "healing_required"})
        self.world.casts.run.assert_not_called()

        self.apply(garajal.CROSSOVER, garajal.THREAD, garajal.REVITALIZED)
        self.world.casts.run.return_value = {"status": "executed", "spell_id": garajal.RETURN}

        def progress(condition, timeout, step):
            self.apply(garajal.THREAD)
            self.assertFalse(condition())
            self.apply()
            self.assertTrue(condition())

        self.world.play._wait.side_effect = progress
        self.assertEqual(garajal._return(self.world, lambda: 8)["status"], "returned")
        self.world.casts.run.assert_called_once_with(self.world, garajal.RETURN, None, 8)

    def test_banishment_cannot_use_the_totem_return_spell(self):
        self.apply(garajal.BANISHMENT, garajal.REVITALIZED)
        self.assertEqual(garajal._return(self.world, lambda: 8), {"status": "crossing_inactive"})
        self.world.casts.run.assert_not_called()
