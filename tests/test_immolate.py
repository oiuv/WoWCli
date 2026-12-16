import time
import unittest
from types import SimpleNamespace

from wowcli.gameplay import immolate
from wowcli.gameplay.combat_log import CombatLog


def _aura(caster, remaining=15000):
    return {"spell_id": immolate.SPELL, "caster_guid": caster, "remaining_ms": remaining,
            "stacks_or_charges": 0}


class ImmolateTests(unittest.TestCase):
    def test_confirms_own_refresh_and_copied_application_separately(self):
        started = time.monotonic() - 0.1
        prior = {"20": (1, started - 5, _aura("5"))}
        slots = {20: {0: (started, _aura("6")), 1: (started, _aura("5", 22500))},
                 21: {0: (started, _aura("5"))},
                 22: {0: (started, _aura("6"))}}
        log = CombatLog()
        for sequence, guid in enumerate(("20", "21", "22"), 1):
            log.events.append({"type": "damage", "method": "spell", "sequence": sequence,
                               "source_guid": "5", "target_guid": guid, "spell_id": immolate.SPELL,
                               "overkill": 0})
        play = SimpleNamespace(combat=SimpleNamespace(auras=slots), objs={},
                               _wait=lambda observe, *_args, **_kwargs: observe())
        world = SimpleNamespace(play=play, combat_log=log, char_guid=5)

        damage, effects = immolate._observe_impact(
            world, immolate.SPELL, {"20", "21", "22"}, prior, 0, started, started + 2, lambda: True,
        )

        self.assertEqual(set(damage), {"20", "21", "22"})
        self.assertEqual({key: effect["change"] for key, effect in effects.items()},
                         {"20": "refreshed", "21": "applied"})
