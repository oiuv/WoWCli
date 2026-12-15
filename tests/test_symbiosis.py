import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import symbiosis


def aura(aura_id, amount):
    return (time.monotonic(), {"spell_id": aura_id, "caster_guid": "1", "remaining_ms": 60000,
                               "effect_mask": 1, "effect_amounts": [amount]})


class SymbiosisTests(unittest.TestCase):
    def setUp(self):
        self.druid = Mock(guid=1, kind="player", combat_reach=1.5)
        self.ally = Mock(guid=2, kind="player", entry=0, combat_reach=1.5)
        self.ally.position.return_value = (4, 0, 0)
        self.ally.alive.return_value = True
        self.play = Mock(known_spells={symbiosis.SPELL}, spellbook_seen=True, pending_worldport=None,
                         talent_layout=None)
        self.play.me.return_value = self.druid
        self.play.is_dead.return_value = False
        self.play.on_taxi.return_value = False
        self.play.objs = {1: self.druid, 2: self.ally}
        self.play.combat.auras = {}
        self.play.combat.complete_auras = {1, 2}
        self.world = SimpleNamespace(play=self.play, char_guid=1, map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: 1, resolve_target={"2": 2}.get,
                                     client_catalog=Mock(), casts=Mock(),
                                     party=SimpleNamespace(group={"members": [{"guid": "1"}, {"guid": "2"}]}))
        self.world.client_catalog.lookup.side_effect = lambda kind, spell: {"name": f"Spell {spell}"}
        self.world.casts.run.return_value = {"status": "executed", "hits": ["1", "2"], "misses": []}

    def test_active_link_cannot_accidentally_use_the_borrowed_spell(self):
        self.play.combat.auras[1] = {1: aura(110309, 110701)}
        result = symbiosis._link(self.world, "2", False, 2)
        self.assertEqual(result["status"], "already_linked")
        self.assertFalse(result["request_sent"])
        self.world.casts.run.assert_not_called()

    def test_link_preserves_partial_observation(self):
        self.play.combat.auras[2] = {1: aura(110484, 113075)}
        result = symbiosis._link(self.world, "2", False, 2)
        self.assertEqual(result["status"], "link_unconfirmed")
        self.assertIsNone(result["druid"])
        self.assertEqual(result["partner"]["borrowed_spell_id"], 113075)

    def test_each_character_reads_the_native_action_amounts(self):
        def receive(ready, timeout, step):
            self.play.combat.auras.update({1: {1: aura(110309, 110701)}, 2: {1: aura(110484, 113075)}})
            self.assertTrue(ready())

        self.play._wait.side_effect = receive
        result = symbiosis._link(self.world, "2", False, 2)
        self.assertEqual(result["status"], "linked")
        self.assertEqual(result["druid"]["borrowed_spell_id"], 110701)
        self.assertEqual(result["partner"]["borrowed_spell_id"], 113075)
        self.world.char_guid = 2
        status = symbiosis.snapshot(self.world)
        self.assertEqual(status["links"][0]["partner"]["borrowed_spell_name"], "Spell 113075")
        self.assertEqual(status["links"][0]["druid"]["borrowed_spell_id"], 110701)
