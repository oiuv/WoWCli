import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import sacrificial_pact


class SacrificialPactTests(unittest.TestCase):
    def test_preview_uses_current_health_of_the_selected_payer(self):
        caster = 1
        for pet_guid, pet_visible, payer, cost in ((0, False, "warlock", 2500),
                                                  (2, True, "demon", 1575),
                                                  (2, False, "demon", None)):
            with self.subTest(pet_guid=pet_guid, pet_visible=pet_visible):
                player = SimpleNamespace(u64=lambda field: pet_guid, health=10000, max_health=50000)
                pet = SimpleNamespace(kind="unit", entry=416, health=6300, max_health=20000)
                combat = Mock()
                combat.blocking_cooldown.return_value = None
                combat.auras = {}
                play = SimpleNamespace(me=lambda: player, pending_worldport=None, known_spells={sacrificial_pact.SPELL},
                                       is_dead=lambda: False, on_taxi=lambda: False, combat=combat,
                                       objs={2: pet} if pet_visible else {})
                world = SimpleNamespace(play=play, map_id=0, char_guid=caster, _mguid=lambda: caster,
                                        client_catalog=None, casts=Mock())

                result = sacrificial_pact._run(world, False, True, 5, 0, 4)

                self.assertEqual(result["status"], "ready")
                self.assertEqual(result["payer"]["kind"], payer)
                self.assertEqual(result["expected_health_cost"], cost)
                self.assertEqual(result["expected_shield"], 4 * cost if cost is not None else None)
                self.assertFalse(result["request_sent"])
                world.casts.run.assert_not_called()
