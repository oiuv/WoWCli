import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import twilight_ward


class TwilightWardTests(unittest.TestCase):
    def test_ward_distinguishes_covered_schools_and_filters_precast_and_other_targets(self):
        caster = 1
        stamp = time.monotonic()
        aura = {"spell_id": twilight_ward.SPELL, "caster_guid": str(caster), "remaining_ms": 30000,
                "effect_mask": 1, "stacks_or_charges": 0, "effect_amounts": [5000]}
        ward = (0, stamp, aura)
        smaller = (0, stamp + 0.1, dict(aura, effect_amounts=[3800], remaining_ms=29900))
        shadow = {"sequence": 4, "time_ms": 200, "type": "damage", "target_guid": "1",
                  "school_mask": 32, "absorbed": 1200}
        fire = dict(shadow, sequence=5, school_mask=4, absorbed=0)
        unknown = dict(shadow, sequence=6, school_mask=None, absorbed=350)
        log = SimpleNamespace(started=stamp - 0.1, sequence=6, events=[
            dict(shadow, sequence=2), dict(shadow, sequence=3, target_guid="2"), shadow, fire, unknown,
        ])
        play = SimpleNamespace(_wait=lambda callback, timeout, step: callback())
        world = SimpleNamespace(play=play, char_guid=caster, combat_log=log)

        with patch.object(twilight_ward.auras, "active_self_aura", return_value=smaller):
            result = twilight_ward._watch(world, ward, 2, 1, lambda: True)

        self.assertEqual([row["covered_school"] for row in result["hits"]], [True, False, None])
        self.assertEqual(result["matching_school_absorbed"], 1200)
        self.assertEqual(result["ward_after"]["remaining_absorb"], 3800)
