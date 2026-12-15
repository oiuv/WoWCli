import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import temporal_shield as shield


class TemporalShieldTests(unittest.TestCase):
    def test_damage_window_ends_before_new_ripples_ticks(self):
        guard = {"spell_id": shield.SPELL, "caster_guid": "7", "remaining_ms": 4000, "stacks_or_charges": 0}
        ripple = dict(guard, spell_id=shield.RIPPLES, remaining_ms=6000)
        applied = (4, 11.0, guard)
        old_ripples = (3, 8.0, ripple)
        slots = {4: applied[1:], 3: old_ripples[1:]}
        combat = SimpleNamespace(auras={7: slots})
        log = SimpleNamespace(started=10.0, sequence=1, events=[])
        timer = patch.object(shield.time, "monotonic", return_value=11.0)
        clock = timer.start()
        self.addCleanup(timer.stop)

        def event(row):
            log.events.append(row)
            log.sequence = row["sequence"]

        hit = {"sequence": 3, "time_ms": 4990, "type": "damage", "target_guid": "7",
               "source_guid": "8", "effective_amount": 600}
        heal = {"sequence": 2, "time_ms": 2000, "type": "heal", "method": "periodic",
                "spell_id": shield.RIPPLES, "target_guid": "7", "source_guid": "7",
                "amount": 200, "effective_amount": 190, "overheal": 10}

        def wait(sample, *_args, **_kwargs):
            event(heal)  # An older Ripples aura is still ticking during this shield.
            self.assertFalse(sample())
            event(hit)
            clock.return_value = 15.0
            slots[3] = (15.0, ripple)
            play.temporal_shield_observer(slots)
            slots.pop(4)
            play.temporal_shield_observer(slots)
            event(dict(hit, sequence=4, effective_amount=999))
            self.assertFalse(sample())
            for sequence in (5, 6, 7):
                event(dict(heal, sequence=sequence))
            clock.return_value = 21.0
            self.assertTrue(sample())

        play = SimpleNamespace(combat=combat, _wait=wait, temporal_shield_observer=None)
        world = SimpleNamespace(play=play, combat_log=log, char_guid=7)
        report = shield.observe(world, applied, old_ripples, 1, 12, lambda: None)
        self.assertEqual(report["observation_end"], "recovery_complete")
        self.assertEqual(report["damage_events"], [hit])
        self.assertEqual([tick["sequence"] for tick in report["healing_ticks"]], [5, 6, 7])
        self.assertEqual((report["damage_taken"], report["effective_healing"], report["overheal"]),
                         (600, 570, 30))
        self.assertIsNone(play.temporal_shield_observer)
