import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import pavalak


class PavalakTests(unittest.TestCase):
    def test_pickup_reports_a_visible_unreachable_bomb_without_clicking(self):
        bomb = SimpleNamespace(guid=12, entry=pavalak.BOMB, alive=lambda: True,
                               position=lambda: (0, 0, 19), npc_flags=pavalak.SPELLCLICK, unit_flags=0)
        play = SimpleNamespace(objs={12: bomb}, combat=SimpleNamespace(auras={}), pending_worldport=None,
                               is_dead=lambda: False, on_taxi=lambda: False, vehicle=False,
                               flight=SimpleNamespace(airborne=False), walk_to=Mock(return_value="stuck"),
                               objects_of=Mock(return_value=[bomb]), _wait=Mock(return_value=False))
        world = SimpleNamespace(char_guid=7, map_id=1011, pos=(0, 0, 0), play=play,
                                on_transport=False, spellclick=Mock())
        self.assertEqual(pavalak._pickup(world, None, lambda: 5), {"status": "bomb_unreachable", "bomb_guid": "12"})
        world.spellclick.assert_not_called()

    def test_throw_correlates_new_damage_from_the_thrower_and_confirms_consumption(self):
        boss = SimpleNamespace(guid=3, position=lambda: (1, 2, 3), alive=lambda: True)
        existing_hit = {"sequence": 2, "spell_id": pavalak.EXPLOSION, "source_guid": "7", "target_guid": "3"}
        other_player = dict(existing_hit, sequence=4, source_guid="8")
        actual_hit = dict(existing_hit, sequence=5, absorbed=500000)
        log = SimpleNamespace(sequence=2, events=[existing_hit])
        auras = {7: {1: (0, {"spell_id": pavalak.CARRYING})}}
        play = SimpleNamespace(combat=SimpleNamespace(auras=auras), nearest=Mock(return_value=boss),
                               pending_worldport=None, is_dead=lambda: False, vehicle=False,
                               flight=SimpleNamespace(airborne=False), on_taxi=lambda: False, _wait=Mock())
        world = SimpleNamespace(char_guid=7, map_id=1011, pos=(0, 0, 0), combat_log=log,
                                play=play, on_transport=False, casts=SimpleNamespace(run=Mock(
                                    return_value={"status": "executed", "spell_id": pavalak.THROW})))

        def observe(predicate, *args, **kwargs):
            log.events.append(other_player)
            log.events.append({"type": "kill", "sequence": 4, "source_guid": "7", "target_guid": "13"})
            self.assertFalse(predicate())
            auras[7].clear()
            self.assertFalse(predicate())
            log.events.append(actual_hit)
            self.assertTrue(predicate())
            return True

        play._wait.side_effect = observe
        result = pavalak._throw(world, None, lambda: 8)
        self.assertEqual(result["status"], "detonated")
        self.assertEqual(result["impacts"], [actual_hit])
        self.assertTrue(result["boss_hit"])
        world.casts.run.assert_called_once_with(world, pavalak.THROW, None, 5, destination=(1, 2, 3))
