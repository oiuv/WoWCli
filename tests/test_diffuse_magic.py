import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import diffuse_magic


class DiffuseMagicTests(unittest.TestCase):
    def test_removed_effect_is_only_credited_as_returned_with_a_fresh_source_aura(self):
        now = time.monotonic()
        monk = 30
        first = {"spell_id": 589, "caster_guid": "3", "flags": 0x10, "remaining_ms": 10000}
        second = dict(first, caster_guid="4")
        slots = {4: {0: (now - 1, second)}}
        play = SimpleNamespace(objs={3: object(), 4: object()}, combat=SimpleNamespace(auras=slots),
                               _wait=lambda predicate, timeout, step: predicate())
        with patch.object(diffuse_magic.damage_observation, "harmful_auras", side_effect=[
            {(589, "3"): first, (589, "4"): second}, {},
        ]):
            transfer = diffuse_magic.AuraTransfer(play, monk)
            slots[3] = {2: (now, first)}
            observation = transfer.confirm({"effect_mask": 1, "effect_amounts": [-90]},
                                           now, now + 1, lambda: None)
        self.assertEqual(observation["observed_spell_damage_reduction_pct"], 90)
        self.assertEqual(observation["harmful_auras_removed"], [first, second])
        self.assertEqual([row["target_guid"] for row in observation["returned_auras"]], ["3"])
