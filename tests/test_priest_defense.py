import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import priest_defense


class GuardianSpiritObservationTests(unittest.TestCase):
    def test_rescue_requires_fresh_recipient_heal_after_aura_removal(self):
        spell = priest_defense.GUARDIAN_SPIRIT
        heal_spell = priest_defense.RESCUE_HEAL
        target = SimpleNamespace(guid=30)
        aura = {"spell_id": spell, "caster_guid": "20", "remaining_ms": None}
        applied = (4, 18.0, aura)
        log = SimpleNamespace(events=[
            {"sequence": 6, "type": "heal", "method": "spell", "spell_id": heal_spell,
             "source_guid": "30", "target_guid": "30"},
        ])
        combat = SimpleNamespace(auras={30: {4: (18.0, aura)}})
        wrong = {"sequence": 7, "type": "heal", "method": "spell", "spell_id": heal_spell,
                 "source_guid": "31", "target_guid": "31"}
        rescue = dict(wrong, sequence=8, source_guid="30", target_guid="30", effective_amount=777)

        def do_wait(ready, wait, *, step):
            self.assertFalse(ready())
            combat.auras[30].clear()
            log.events.append(wrong)
            self.assertFalse(ready())
            log.events.append(rescue)
            self.assertTrue(ready())
            return True

        world = SimpleNamespace(play=SimpleNamespace(combat=combat, _wait=do_wait), combat_log=log)
        result = priest_defense._observe_rescue(world, target, applied, 6, 2, lambda: None)
        self.assertEqual(result, {"status": "triggered", "heal": rescue})

    def test_visible_aura_without_a_heal_remains_unconfirmed(self):
        aura = {"spell_id": priest_defense.GUARDIAN_SPIRIT, "caster_guid": "20", "remaining_ms": None}
        combat = SimpleNamespace(auras={30: {4: (18.0, aura)}})
        wait = Mock(side_effect=lambda ready, *_args, **_kw: ready())
        world = SimpleNamespace(play=SimpleNamespace(combat=combat, _wait=wait),
                                combat_log=SimpleNamespace(events=[]))
        result = priest_defense._observe_rescue(world, SimpleNamespace(guid=30), (4, 18.0, aura), 0, 1,
                                                 lambda: None)
        self.assertEqual(result, {"status": "unconfirmed"})
