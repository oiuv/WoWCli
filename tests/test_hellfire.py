import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import hellfire
from wowcli.gameplay.combat_log import CombatLog


class HellfireTests(unittest.TestCase):
    def test_immolation_override_fallback_uses_the_observed_form_aura(self):
        world = SimpleNamespace()
        with (patch.object(hellfire, "spell_override", return_value=None),
              patch.object(hellfire.auras, "active_self_aura", return_value=(0, 0, {}))):
            self.assertEqual(hellfire._variant(world), {"spell_id": hellfire.IMMOLATION,
                                                        "override_aura_id": hellfire.metamorphosis.OVERRIDES})

    def test_observer_keeps_self_damage_separate_from_enemy_hits(self):
        log = CombatLog()
        log.events.extend([
            {"type": "damage", "spell_id": hellfire.SPELL, "source_guid": "11", "target_guid": "11", "sequence": 1},
            {"type": "damage", "spell_id": hellfire.AREA_DAMAGE, "source_guid": "12", "target_guid": "11", "sequence": 2},
            {"type": "damage", "spell_id": hellfire.AREA_DAMAGE, "source_guid": "11", "target_guid": "13", "sequence": 3},
        ])
        log.sequence = 3
        world = SimpleNamespace(char_guid=11, combat_log=log)

        observed = hellfire._observe(world, 0, 0, lambda: True)

        self.assertEqual([row["sequence"] for row in observed["self_damage"]], [1])
        self.assertEqual([row["sequence"] for row in observed["enemy_damage"]], [3])
