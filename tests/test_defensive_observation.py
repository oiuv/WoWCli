import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import damage_observation


class DefensiveObservationTests(unittest.TestCase):
    def test_report_only_harmful_auras_missing_before_their_expected_expiration(self):
        curse = {"spell_id": 34441, "caster_guid": "10", "flags": 0x10, "remaining_ms": 3000}
        expired = dict(curse, spell_id=3439, remaining_ms=200)
        still_active = dict(curse, caster_guid="11")
        helpful = dict(curse, spell_id=20217, flags=0x02)
        combat = SimpleNamespace(snapshot=lambda guid: {"auras": [still_active, helpful]})
        play = SimpleNamespace(combat=combat)
        before = {(aura["spell_id"], aura["caster_guid"]): aura for aura in (curse, expired, still_active)}
        with patch.object(damage_observation.time, "monotonic", return_value=20.5):
            self.assertEqual(damage_observation.removed_auras(play, 30, before, 20), [curse])

    def test_immunity_requires_fresh_incoming_immune_event_while_shield_is_active(self):
        aura = {"spell_id": 642, "caster_guid": "30", "remaining_ms": None}
        slots = {4: (18.0, aura)}
        combat = SimpleNamespace(auras={30: slots})
        old = {"sequence": 1, "time_ms": 5000, "type": "miss", "target_guid": "30", "reason_name": "IMMUNE"}
        already_received = dict(old, sequence=4, time_ms=8010)
        log = SimpleNamespace(started=10.0, sequence=4, events=[
            old, dict(old, sequence=2, time_ms=7999), dict(old, sequence=3, time_ms=8001, target_guid="31"),
            already_received,
        ])
        incoming = dict(already_received, sequence=6, time_ms=8200)

        def wait(collect, *_args, **_kwargs):
            self.assertFalse(collect())
            log.events.extend([dict(incoming, sequence=5, reason_name="ABSORB"), incoming])
            log.sequence = 6
            self.assertFalse(collect())
            self.assertFalse(collect())
            slots.clear()
            log.events.append(dict(incoming, sequence=7))
            log.sequence = 7
            self.assertTrue(collect())

        target = SimpleNamespace(guid=30)
        world = SimpleNamespace(play=SimpleNamespace(combat=combat, _wait=wait), combat_log=log)
        report = damage_observation.observe_immunity(world, target, (4, 18.0, aura), 1, 8, lambda: None)
        self.assertEqual(report, {"status": "observed", "end_reason": "aura_ended",
                                  "events": [already_received, incoming]})
