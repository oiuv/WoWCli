import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import vojak


class VojakTests(unittest.TestCase):
    def test_start_sends_the_observed_menu_id_for_the_defense_option(self):
        yang = SimpleNamespace(guid=21, npc_flags=vojak.GOSSIP, alive=lambda: True, position=lambda: (1, 2, 3))
        play = SimpleNamespace(objs={21: yang}, nearest=lambda *a, **kw: yang, pending_worldport=None,
                               is_dead=lambda: False, vehicle=None, flight=SimpleNamespace(airborne=False),
                               on_taxi=lambda: False, face=Mock())
        world = SimpleNamespace(play=play, pos=(1, 1, 3), map_id=vojak.MAP_ID, gossip=None, on_transport=False)

        def open_menu(guid):
            world.gossip = {"guid": guid, "menu": 0, "text": vojak.START_TEXT_ID,
                            "options": [{"id": 0, "text": vojak.START_TEXT, "coded": False, "money": 0}]}

        world.gossip_hello = Mock(side_effect=open_menu)
        world.gossip_select = Mock(side_effect=lambda *a: setattr(yang, "npc_flags", 0))
        play._wait = lambda condition, timeout, step: self.assertTrue(condition())
        self.assertEqual(vojak._start(world, lambda: 6), {"status": "started", "yang_guid": "21"})
        world.gossip_select.assert_called_once_with(0, 21, 0)

    def test_throw_requires_a_fresh_puddle_from_the_current_player(self):
        auras = {1: (0, {"spell_id": vojak.CARRYING})}
        receipt = {"sequence": 2, "type": "summon", "spell_id": vojak.SUMMON,
                   "source_guid": "7", "target_guid": "98"}
        log = SimpleNamespace(sequence=2, events=[receipt])
        play = SimpleNamespace(combat=SimpleNamespace(auras={7: auras}), pending_worldport=None,
                               is_dead=lambda: False, vehicle=None, flight=SimpleNamespace(airborne=False),
                               on_taxi=lambda: False)
        casts = Mock()
        casts.run.return_value = {"status": "executed", "spell_id": vojak.THROW}
        world = SimpleNamespace(play=play, casts=casts, combat_log=log, char_guid=7, map_id=vojak.MAP_ID,
                                pos=(1, 2, 3), on_transport=False)

        def wait(condition, timeout, step):
            auras.clear()
            log.events.extend((dict(receipt, sequence=3, source_guid="8"),
                               dict(receipt, sequence=4, spell_id=404)))
            self.assertFalse(condition())

        play._wait = wait
        point = (4, 5, 6)
        result = vojak._throw(world, point, lambda: 7)
        self.assertEqual(result["status"], "throw_unconfirmed")
        self.assertIsNone(result["summon"])
        casts.run.assert_called_once_with(world, vojak.THROW, None, 5.0, destination=point)
