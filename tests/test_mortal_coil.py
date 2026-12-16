import time
import unittest
from types import SimpleNamespace

from wowcli.gameplay import mortal_coil


class MortalCoilTests(unittest.TestCase):
    def test_control_requires_horror_effect_and_heal_must_match_the_self_cast(self):
        now = time.monotonic()
        heal = {"sequence": 12, "type": "heal", "method": "spell", "spell_id": mortal_coil.HEAL,
                "source_guid": "1", "target_guid": "1"}
        aura = {"spell_id": mortal_coil.SPELL, "caster_guid": "1", "remaining_ms": 3000,
                "effect_mask": mortal_coil.HORROR_EFFECT}
        play = SimpleNamespace(
            _wait=lambda callback, timeout, step: callback(),
            combat=SimpleNamespace(auras={
                2: {0: (now, dict(aura, effect_mask=8))},
                3: {0: (now, aura)},
                5: {0: (now - 2, aura)},
                6: {0: (now, dict(aura, caster_guid="9"))},
            }),
        )
        log = SimpleNamespace(events=[dict(heal, sequence=10), dict(heal, spell_id=1234),
                                      dict(heal, source_guid="9"), dict(heal, target_guid="8"), heal])
        world = SimpleNamespace(char_guid=1, play=play, combat_log=log)
        cast = {"hits": ["1", "2", "3", "5", "6"], "misses": [{"guid": "4", "reason_name": "IMMUNE"}]}

        control, heals = mortal_coil._observe(world, 2, cast, now - 1, 10, now + 5, lambda: True)

        self.assertEqual([(row["guid"], row["status"]) for row in control],
                         [("2", "aura_without_horror"), ("3", "horrified"), ("4", "missed"),
                          ("5", "horror_unconfirmed"), ("6", "horror_unconfirmed")])
        self.assertEqual(heals, [heal])
