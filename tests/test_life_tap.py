from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import life_tap


class LifeTapTests(unittest.TestCase):
    def test_blocks_a_cast_at_the_server_health_threshold(self):
        unit = SimpleNamespace(health=150, max_health=1000, fields={1: 100, 2: 1000})
        play = SimpleNamespace(me=lambda: unit, pending_worldport=None, is_dead=lambda: False,
                               on_taxi=lambda: False, known_spells={1454},
                               cast_control=SimpleNamespace(active=None), talent_layout=None,
                               combat=SimpleNamespace(auras={}))
        world = SimpleNamespace(play=play, char_guid=4, map_id=1, _mguid=lambda: 4)
        with patch.object(life_tap.auras, "active_self_aura", return_value=None):
            result = life_tap._run(world, (1, 2), False, 5)
        self.assertEqual(result["status"], "health_too_low")
        self.assertFalse(result["request_sent"])
        self.assertEqual(result["expected_mana_energize"], 150)

    def test_destruction_cannot_cast_the_passive_replacement(self):
        unit = SimpleNamespace()
        play = SimpleNamespace(me=lambda: unit, pending_worldport=None, is_dead=lambda: False,
                               on_taxi=lambda: False, known_spells={1454, 111546})
        world = SimpleNamespace(play=play, char_guid=4, map_id=1, _mguid=lambda: 4)
        result = life_tap._run(world, (1, 2), False, 5)
        self.assertEqual(result["status"], "passive_replacement")
        self.assertEqual(result["replacement_spell_id"], 111546)
        self.assertFalse(result["request_sent"])

    def test_absorb_capacity_uses_only_the_healing_absorb_effect(self):
        aura = {"effect_mask": 4, "effect_amounts": [0, 0, 48844]}
        with patch.object(life_tap.auras, "reported_aura", return_value=aura):
            self.assertEqual(life_tap._absorb(object())["remaining_healing_absorb"], 48844)
            aura["effect_mask"] = 1
            self.assertIsNone(life_tap._absorb(object())["remaining_healing_absorb"])
