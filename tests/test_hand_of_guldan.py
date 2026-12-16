import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import hand_of_guldan as hand


class HandOfGuldanTests(unittest.TestCase):
    def test_empty_shared_pool_blocks_the_replacement_without_casting(self):
        me = SimpleNamespace(fields={54: 160})
        play = SimpleNamespace(me=lambda: me, pending_worldport=None, known_spells={hand.HAND},
                               on_taxi=lambda: False, is_dead=lambda: False, cast_control=SimpleNamespace(active=None))
        world = SimpleNamespace(play=play, char_guid=10, map_id=0, pos=(0, 0, 0), _mguid=lambda: 10,
                                casts=Mock(), spell_charges=Mock())
        world.spell_charges.snapshot.return_value = {"charges": [{"available": 0, "category_id": 1225}]}

        with patch.object(hand, "_variant", return_value=(hand.CHAOS_WAVE, None)):
            result = hand._run(world, "20", None, False, 6, 50, ())

        self.assertEqual(result["status"], "no_charges")
        self.assertEqual(result["spell_id"], hand.CHAOS_WAVE)
        self.assertFalse(result["request_sent"])
        world.casts.run.assert_not_called()
        world.spell_charges.snapshot.assert_called_once_with(spell=hand.HAND)

    def test_observation_groups_the_casters_aoe_damage_and_recent_debuffs(self):
        hit = {"sequence": 3, "source_guid": "10", "target_guid": "20", "type": "damage",
               "method": "spell", "spell_id": hand.HAND_DAMAGE}
        second = dict(hit, sequence=5, target_guid="21")
        events = [dict(hit, sequence=1), dict(hit, sequence=2, source_guid="11"), hit,
                  dict(hit, sequence=4, method="periodic"), second]
        aura = {"spell_id": hand.SHADOWFLAME, "caster_guid": "10", "remaining_ms": None}
        world = SimpleNamespace(
            play=SimpleNamespace(_wait=lambda callback, delay, step: callback(),
                                 combat=SimpleNamespace(auras={20: {0: (18, aura)}, 21: {0: (8, aura)}})),
            char_guid=10, combat_log=SimpleNamespace(events=events),
        )
        result = hand._observe(world, hand.HAND, 2, 10, 22, lambda: True)

        self.assertEqual(result["impacts"], [hit, second])
        self.assertEqual([row["guid"] for row in result["debuffs"]], ["20"])

        glyph_hit = dict(hit, sequence=6, spell_id=hand.GLYPH_DAMAGE)
        events.append(glyph_hit)
        result = hand._observe(world, hand.GLYPH_HAND, 2, 10, 22, lambda: True)

        self.assertEqual(result["impacts"], [glyph_hit])
        self.assertEqual([row["guid"] for row in result["debuffs"]], ["20"])
