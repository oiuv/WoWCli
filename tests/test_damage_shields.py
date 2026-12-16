import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import damage_shields as shields


class DamageShieldTests(unittest.TestCase):
    def test_absorb_capacity_matches_the_effect_index(self):
        aura = {"effect_mask": 3, "effect_amounts": [350, 50]}
        wrapped = shields._describe(aura, ((0, "school"),), "Life Cocoon")
        self.assertEqual(wrapped["absorb_effects"], [{"index": 0, "kind": "school", "remaining_absorb": 350}])
        self.assertIsNone(shields.remaining_absorb(dict(aura, effect_amounts=[]), 0))
        self.assertIsNone(shields.remaining_absorb(dict(aura, effect_amounts=[-1]), 0))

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

    def test_barrier_keeps_the_final_absorbed_hit_when_the_aura_is_removed(self):
        aura = {"spell_id": 11426, "caster_guid": "7", "remaining_ms": 60000,
                "effect_amounts": [1000], "effect_mask": 1, "stacks_or_charges": 0}
        initial = (4, 11.0, aura)
        slots = {4: initial[1:]}
        unit = SimpleNamespace(guid=7)
        combat = SimpleNamespace(auras={7: slots})
        first = {"sequence": 2, "time_ms": 1200, "type": "damage", "target_guid": "7", "absorbed": 450}
        finishing = dict(first, sequence=3, time_ms=1300, absorbed=550)
        stale = dict(first, sequence=1, time_ms=990, absorbed=17)
        log = SimpleNamespace(started=10.0, sequence=1, events=[stale])

        def wait(sample, *_args, **_kwargs):
            slots[4] = (11.2, dict(aura, remaining_ms=59800, effect_amounts=[550]))
            log.events.append(first)
            log.sequence = 2
            self.assertFalse(sample())
            slots.clear()
            log.events.append(finishing)
            log.sequence = 3
            self.assertTrue(sample())

        world = SimpleNamespace(play=SimpleNamespace(objs={7: unit}, combat=combat, _wait=wait),
                                combat_log=log)
        result = shields.observe_school_absorb(world, unit, initial, 1, 5, lambda: True)
        self.assertEqual(result["observation_end"], "aura_removed")
        self.assertIsNone(result["remaining_absorb"])
        self.assertEqual(result["capacity_changes"], [{"previous_absorb": 1000, "remaining_absorb": 550}])
        self.assertEqual(result["absorbed_hits"], [first, finishing])
        self.assertEqual(result["incoming_absorbed_total"], 1000)

    def test_barrier_is_self_only_even_for_a_visible_player(self):
        player = SimpleNamespace(kind="player")
        other = SimpleNamespace(kind="player")
        play = SimpleNamespace(me=lambda: player, pending_worldport=None, known_spells={11426},
                               spellbook_seen=True, is_dead=lambda: False, on_taxi=lambda: False,
                               objs={7: player, 8: other})
        world = SimpleNamespace(char_guid=7, map_id=0, play=play, client_catalog=None, _mguid=lambda: 7,
                                resolve_target=lambda token: int(token))
        result = shields._apply(world, 11426, "8", True, 2)
        self.assertEqual(result["status"], "self_only")
        self.assertFalse(result["request_sent"])
