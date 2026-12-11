import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import baine


class BaineTotemTests(unittest.TestCase):
    def test_throw_requires_a_new_damage_event_from_the_player_to_baine(self):
        carrying = {1: (0, {"spell_id": baine.CARRYING})}
        item = {"sequence": 2, "type": "damage", "spell_id": baine.IMPACT,
                "source_guid": "7", "target_guid": "39"}
        events = [item]
        boss = SimpleNamespace(guid=39, alive=lambda: True, position=lambda: (10, 20, 30))
        play = SimpleNamespace(combat=SimpleNamespace(auras={7: carrying}), nearest=lambda *a, **kw: boss,
                               pending_worldport=None, is_dead=lambda: False, vehicle=None,
                               flight=SimpleNamespace(airborne=False), on_taxi=lambda: False)
        casts = Mock()
        casts.run.return_value = {"status": "executed", "spell_id": baine.THROW}
        world = SimpleNamespace(play=play, char_guid=7, pos=(12, 21, 30), on_transport=False, map_id=baine.MAP_ID,
                                combat_log=SimpleNamespace(sequence=2, events=events), casts=casts)

        def wait(condition, timeout, step):
            carrying.clear()
            events.extend((dict(item, sequence=3, source_guid="8"), dict(item, sequence=4, target_guid="40")))
            self.assertFalse(condition())

        play._wait = wait
        self.assertEqual(baine._throw(world, lambda: 8)["status"], "impact_unconfirmed")
        casts.run.assert_called_once_with(world, baine.THROW, None, 5.0, destination=(10, 20, 30))
        self.assertEqual(baine._throw(world, lambda: 8), {"status": "no_totem"})

    def test_pickup_stays_out_of_click_range_when_approach_fails(self):
        totem = SimpleNamespace(guid=81, position=lambda: (0, 0, 20), alive=lambda: True,
                                npc_flags=baine.SPELLCLICK, unit_flags=0)
        play = SimpleNamespace(combat=SimpleNamespace(auras={}), objects_of=lambda *a: [totem],
                               objs={81: totem}, pending_worldport=None, is_dead=lambda: False, vehicle=None,
                               flight=SimpleNamespace(airborne=False), on_taxi=lambda: False, walk_to=Mock())
        world = SimpleNamespace(play=play, char_guid=7, pos=(0, 0, 10), on_transport=False,
                                map_id=baine.MAP_ID, spellclick=Mock())
        self.assertEqual(baine._pickup(world, 81, lambda: 8), {"status": "totem_unreachable", "totem_guid": "81"})
        self.assertTrue(play.walk_to.call_args.kwargs["require_path"])
        world.spellclick.assert_not_called()
