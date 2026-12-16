import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import brimstone


class BrimstoneTests(unittest.TestCase):
    def test_active_mode_rejects_a_different_observed_spell_override(self):
        world = SimpleNamespace(char_guid=10, play=SimpleNamespace(known_spells={17962}), casts=Mock())
        result = {"before": {"active": True, "ember_units": 10}}
        with patch.object(brimstone, "spell_override", return_value={"spell_id": 116858}):
            actual = brimstone._cast_area(world, result, 17962, "target", False, 8, (100, 110), None, lambda: True)
        self.assertEqual(actual["status"], "unexpected_override")
        self.assertEqual(actual["expected_spell_id"], 108685)
        world.casts.run.assert_not_called()

    def test_area_receipts_require_matching_spell_caster_and_fresh_aura(self):
        caster = 10
        hit = "20"
        spell = brimstone.VARIANTS[348]
        aura = {"spell_id": spell, "caster_guid": str(caster), "remaining_ms": None}
        play = Mock()
        play.combat.auras = {20: {2: (1.0, aura)}}
        damage = {"sequence": 5, "type": "damage", "method": "spell", "spell_id": spell,
                  "source_guid": str(caster), "target_guid": hit, "effective_amount": 25, "overkill": 0}
        wrong_caster = dict(damage, sequence=6, source_guid="12")
        wrong_spell = dict(damage, sequence=7, spell_id=348)
        receipt = dict(damage, sequence=8)
        log = SimpleNamespace(events=[damage, wrong_caster, wrong_spell, receipt])
        world = SimpleNamespace(play=play, char_guid=caster, combat_log=log)
        now = 3.0

        def wait(check, timeout, step):
            nonlocal now
            self.assertFalse(check())
            play.combat.auras[20][2] = (2.5, aura)
            self.assertFalse(check())
            now = 3.3
            self.assertTrue(check())

        play._wait.side_effect = wait
        with patch.object(brimstone.time, "monotonic", side_effect=lambda: now):
            damage_rows, debuffs = brimstone._observe(world, {"hits": [hit]}, spell, 5, 2.0, 8.0, lambda: True)
        self.assertEqual(damage_rows, [receipt])
        self.assertEqual(debuffs, [{"guid": hit, "aura": dict(aura, slot=2)}])
