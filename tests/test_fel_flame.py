import unittest
from unittest.mock import patch
from types import SimpleNamespace

from wowcli.gameplay import brimstone, ember_builders


class FelFlameTests(unittest.TestCase):
    def test_movement_checks_match_directional_step_limits(self):
        self.assertEqual(ember_builders._parse_move("left,6.5"), ("left", 6.5))
        for option in ("left", "up,4", "right,0", "forward,21", "back,nan"):
            with self.subTest(option=option), self.assertRaises(ValueError):
                ember_builders._parse_move(option)

    def test_resource_uses_active_power_maximum(self):
        unit_start = 8
        player = SimpleNamespace(fields={unit_start + 0x01A + 3: 10, unit_start + 0x020 + 3: 0,
                                         unit_start + 0x01A + 4: 200, unit_start + 0x020 + 4: 1000})
        self.assertEqual(ember_builders._fel_flame_resource(player, unit_start),
                         {"name": "demonic_fury", "power_type": 15, "slot": 4, "before": 200, "maximum": 1000})

    def test_active_resource_missing_from_create_updates_starts_at_zero(self):
        unit_start = 8
        player = SimpleNamespace(fields={unit_start + 0x020 + 4: 1000})
        self.assertEqual(ember_builders._fel_flame_resource(player, unit_start)["before"], 0)

    def test_brimstone_fallback_only_applies_to_supported_spells(self):
        world = SimpleNamespace()
        with patch.object(brimstone, "spell_override", return_value=None), patch.object(
            brimstone.auras, "active_self_aura", return_value=(0, 0, {"spell_id": brimstone.SPELL}),
        ) as active:
            self.assertIsNone(brimstone.spell_variant(world, ember_builders.FEL_FLAME))
            active.assert_not_called()
