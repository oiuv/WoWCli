import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import immerseus


class ImmerseusTests(unittest.TestCase):
    def setUp(self):
        self.boss = SimpleNamespace(guid=41, position=lambda: (0, 0, 0), attackable=lambda: True)
        self.puddle = SimpleNamespace(guid=43, entry=immerseus.CONTAMINATED_PUDDLE, health=10,
                                      position=lambda: (25, 0, 0), alive=lambda: True)
        self.auras = {41: {1: (0, {"spell_id": immerseus.SPLIT})}}
        play = SimpleNamespace(combat=SimpleNamespace(auras=self.auras), objs={43: self.puddle},
                               nearest=lambda *a, **kw: self.boss, pending_worldport=None,
                               objects_of=lambda entry, _: [self.puddle] if entry == self.puddle.entry else [],
                               is_dead=lambda: False, vehicle=None, flight=SimpleNamespace(airborne=False),
                               on_taxi=lambda: False, face=Mock())
        log = SimpleNamespace(sequence=1, events=[])
        self.world = SimpleNamespace(play=play, char_guid=5, on_transport=False, map_id=immerseus.MAP_ID,
                                     pos=(26, 0, 0), combat_log=log, casts=Mock())
        self.world.casts.run.return_value = {"status": "executed"}

    def test_damage_cannot_select_a_contaminated_puddle(self):
        result = immerseus._cast_at_puddle(self.world, "damage", 585, 43, lambda: 7)
        self.assertEqual(result, {"status": "puddle_unavailable"})
        self.world.casts.run.assert_not_called()

    def test_heal_ignores_another_players_healing_even_if_the_puddle_is_purified(self):
        def wait(condition, timeout, step):
            self.auras[43] = {1: (0, {"spell_id": immerseus.PURIFIED})}
            self.world.combat_log.events.extend([
                {"type": "heal", "sequence": 1, "spell_id": 2061, "source_guid": "5", "target_guid": "43"},
                {"type": "heal", "sequence": 2, "spell_id": 2061, "source_guid": "6", "target_guid": "43"},
            ])
            self.assertFalse(condition())

        self.world.play._wait = wait
        result = immerseus._cast_at_puddle(self.world, "heal", 2061, 43, lambda: 7)
        self.assertEqual(result["status"], "impact_unconfirmed")
        self.world.casts.run.assert_called_once_with(self.world, 2061, 43, 7)
