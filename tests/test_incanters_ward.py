import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import incanters_ward


class IncantersWardTests(unittest.TestCase):
    def test_removal_batch_keeps_the_depletion_hit_and_filters_later_hits(self):
        aura = {"spell_id": 1463, "caster_guid": "4", "remaining_ms": 8000,
                "stacks_or_charges": 0, "effect_mask": 3, "effect_amounts": [500, 18]}
        applied = (3, 12.0, aura)
        slots = {3: (applied[1], aura)}
        log = SimpleNamespace(started=10.0, sequence=1, events=[])
        passive = {"spell_id": 116267, "caster_guid": "4", "remaining_ms": 25000,
                   "stacks_or_charges": 0, "effect_mask": 1, "effect_amounts": [15]}
        first = {"sequence": 2, "time_ms": 2100, "type": "damage", "target_guid": "4", "absorbed": 200}
        last = dict(first, sequence=3, time_ms=2900, absorbed=300)
        mana = {"sequence": 4, "type": "energize", "source_guid": "4", "target_guid": "4",
                "spell_id": 113842, "power_type": 0, "amount": 1500}
        unrelated = dict(mana, sequence=5, spell_id=122)
        late_damage = dict(first, sequence=6, time_ms=3050, absorbed=800)
        timer = patch.object(incanters_ward.time, "monotonic", return_value=12.1)
        clock = timer.start()
        self.addCleanup(timer.stop)

        def wait(collect, *_args, **_kwargs):
            slots[3] = (12.1, dict(aura, effect_amounts=[300, 18], remaining_ms=7900))
            log.events.append(first)
            log.sequence = 2
            self.assertFalse(collect())
            slots.pop(3)
            slots[4] = (12.9, passive)
            log.events.extend([last, mana, unrelated])
            log.sequence = 5
            clock.return_value = 12.9
            self.assertFalse(collect())
            log.events.append(late_damage)
            log.sequence = 6
            clock.return_value = 13.4
            self.assertTrue(collect())

        world = SimpleNamespace(char_guid=4, combat_log=log, play=SimpleNamespace(
            _wait=wait, combat=SimpleNamespace(auras={4: slots})))
        result = incanters_ward.observe(world, applied, None, 1, 10, lambda: None)
        self.assertEqual(result["end_reason"], "aura_ended")
        self.assertEqual(result["minimum_capacity_spent"], 200)
        self.assertEqual(result["incoming_absorbed_total"], 500)
        self.assertEqual(result["absorbed_hits"], [first, last])
        self.assertEqual(result["mana_events"], [mana])
        self.assertEqual(result["damage_bonus"]["spell_damage_pct"], 15)
