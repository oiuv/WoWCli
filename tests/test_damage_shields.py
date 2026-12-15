import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import damage_shields as shields


class DamageShieldTests(unittest.TestCase):
    def test_absorb_capacity_matches_the_effect_index(self):
        aura = {"effect_mask": 3, "effect_amounts": [350, 50]}
        wrapped = shields._describe(aura, ((0, "school"),), "Life Cocoon")
        self.assertEqual(wrapped["absorb_effects"], [{"index": 0, "kind": "school", "remaining_absorb": 350}])
        self.assertIsNone(shields._capacity(dict(aura, effect_amounts=[]), 0))
        self.assertIsNone(shields._capacity(dict(aura, effect_amounts=[-1]), 0))

    def test_wait_ignores_time_and_reports_capacity_changes(self):
        unit = SimpleNamespace(kind="player")
        aura = {"slot": 1, "spell_id": 17, "caster_guid": "7", "remaining_ms": 5000,
                "effect_mask": 1, "effect_amounts": [600]}
        combat = SimpleNamespace(snapshot=lambda guid: {"auras": [aura], "aura_baseline_received": True})
        play = SimpleNamespace(me=lambda: unit, pending_worldport=None, known_spells=set(),
                               spellbook_seen=True, objs={7: unit}, combat=combat)

        def wait(predicate, budget, step):
            aura["remaining_ms"] = 4500
            self.assertFalse(predicate())
            aura["effect_amounts"] = [250]
            return predicate()

        play._wait = wait
        world = SimpleNamespace(char_guid=7, map_id=0, play=play, client_catalog=None)
        result = shields._state(world, "self", 2)
        self.assertEqual(result["status"], "changed")
        self.assertEqual(result["previous_shields"][0]["absorb_effects"][0]["remaining_absorb"], 600)
        self.assertEqual(result["shields"][0]["absorb_effects"][0]["remaining_absorb"], 250)

    def test_weakened_soul_blocks_only_ordinary_power_word_shield(self):
        unit = SimpleNamespace(kind="player", alive=lambda: True)
        state = {"auras": [{"spell_id": 6788, "remaining_ms": 5000}], "aura_baseline_received": True}
        combat = SimpleNamespace(snapshot=lambda guid: state, blocking_cooldown=Mock(return_value=None))
        play = SimpleNamespace(me=lambda: unit, pending_worldport=None, known_spells={17, 123258, 116849},
                               spellbook_seen=True, is_dead=lambda: False, on_taxi=lambda: False,
                               objs={7: unit}, combat=combat)
        world = SimpleNamespace(char_guid=7, char_name="Shield Caster", map_id=0, play=play, client_catalog=None,
                                _mguid=lambda: 7, party=SimpleNamespace(group=None))
        self.assertEqual(shields._apply(world, 17, "self", True, 2)["status"], "weakened_soul")
        self.assertEqual(shields._apply(world, 123258, "self", True, 2)["status"], "ready")
        self.assertEqual(shields._apply(world, 116849, "self", True, 2)["status"], "ready")

    def test_sacred_shield_distinguishes_capacity_loss_from_a_new_pulse(self):
        data = {"effect_mask": 1, "effect_amounts": [413], "stacks_or_charges": 0, "remaining_ms": 6000}
        first = (1, 10.0, data)
        weaker = (1, 12.0, dict(data, effect_amounts=[250], remaining_ms=4000))
        renewed = (1, 16.0, data)
        self.assertEqual(shields._pulse_change(None, first), "applied")
        self.assertIsNone(shields._pulse_change(first, (1, 12.0, dict(data, remaining_ms=4000))))
        self.assertEqual(shields._pulse_change(first, weaker), "capacity_changed")
        self.assertEqual(shields._pulse_change(weaker, renewed), "refreshed")
        self.assertEqual(shields._pulse_change(renewed, None), "removed")
