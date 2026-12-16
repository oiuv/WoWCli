import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import brimstone, ember_builders


class EmberBuilderTests(unittest.TestCase):
    def test_uses_current_area_variant_when_override_data_is_unavailable(self):
        world = SimpleNamespace()
        for spell in (ember_builders.CONFLAGRATE, ember_builders.INCINERATE):
            with self.subTest(spell=spell), patch.object(brimstone, "spell_override", return_value=None), patch.object(
                brimstone.auras, "active_self_aura", return_value=(0, 0, {"spell_id": brimstone.SPELL}),
            ):
                self.assertEqual(brimstone.spell_variant(world, spell),
                                 {"spell_id": brimstone.VARIANTS[spell], "override_aura_id": brimstone.SPELL})

    def test_slow_receipts_only_include_this_cast_and_caster(self):
        aura = {"spell_id": ember_builders.CONFLAGRATE, "caster_guid": "10", "remaining_ms": None}
        combat = SimpleNamespace(auras={20: {0: (9, aura)}, 21: {0: (11, aura)},
                                        22: {0: (11, dict(aura, caster_guid="11"))}})
        world = SimpleNamespace(char_guid=10, play=SimpleNamespace(combat=combat))

        observed = ember_builders._slows(world, ember_builders.CONFLAGRATE, {"20", "21", "22"}, 10)

        self.assertEqual([row["target_guid"] for row in observed], ["21"])
