import time
import unittest
from types import SimpleNamespace

from wowcli.gameplay import affliction_dots


class AfflictionDotsTests(unittest.TestCase):
    def test_agony_tick_does_not_confirm_a_refresh(self):
        before = (1, 120., {"remaining_ms": 8000, "stacks_or_charges": 6})
        tick = (1, 122., {"remaining_ms": 6000, "stacks_or_charges": 7})
        refreshed = (1, 122.1, {"remaining_ms": 23400, "stacks_or_charges": 7})

        self.assertIsNone(affliction_dots._change(before, tick, 121.9))
        self.assertEqual(affliction_dots._change(before, refreshed, 121.9), "refreshed")

    def test_plan_uses_the_casters_actual_corruption_aura(self):
        started = time.monotonic()
        caster_aura = {"spell_id": 146739, "caster_guid": "7", "remaining_ms": 1000}
        foreign_aura = {"spell_id": 146739, "caster_guid": "8", "remaining_ms": 15000}
        combat = SimpleNamespace(auras={32: {0: (started, foreign_aura), 1: (started, caster_aura)}})
        play = SimpleNamespace(combat=combat, known_spells={172}, spellbook_seen=True)
        world = SimpleNamespace(play=play, char_guid=7)

        row = affliction_dots._plan_entry(world, 32, "corruption", 3)
        self.assertEqual((row["spell_id"], row["aura_spell_id"], row["action"]), (172, 146739, "refresh"))
        self.assertEqual(row["aura"]["caster_guid"], "7")
        self.assertEqual(affliction_dots._plan_entry(world, 32, "corruption", 0)["action"], "keep")
        del combat.auras[32][1]
        self.assertEqual(affliction_dots._plan_entry(world, 32, "corruption", 0)["action"], "apply")
