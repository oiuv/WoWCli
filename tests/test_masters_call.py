import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay.pets import masters_call


class MastersCallTests(unittest.TestCase):
    def setUp(self):
        self.me = Mock(guid=1, kind="player", entry=1, combat_reach=1.5)
        self.me.u64.return_value = 2
        self.pet = Mock(guid=2, kind="unit", entry=42713, combat_reach=1.5)
        self.pet.position.return_value = (-30, 0, 0)
        self.ally = Mock(guid=3, kind="player", entry=1, combat_reach=1.5)
        self.ally.position.return_value = (30, 0, 0)
        play = Mock(pending_worldport=None, known_spells={53271}, objs={1: self.me, 2: self.pet, 3: self.ally})
        play.me.return_value = self.me
        play.is_dead.return_value = play.on_taxi.return_value = False
        play.combat.blocking_cooldown.return_value = None
        play.combat.snapshot.return_value = {"auras": [], "aura_baseline_received": True}
        play.combat.auras = {}
        self.world = SimpleNamespace(play=play, char_guid=1, map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: 1, client_catalog=None, casts=Mock(),
                                     resolve_target={"3": 3}.get)

    def test_checks_pet_to_target_even_when_both_are_near_hunter(self):
        result = masters_call._run(self.world, "3", False, 1, 8)
        self.assertEqual(result["status"], "out_of_range")
        self.assertEqual(result["ranges"]["pet_to_target"]["distance_yards"], 60)
        self.world.casts.run.assert_not_called()

    def test_pet_and_hunter_need_separate_fresh_auras(self):
        def cast(*args, **kwargs):
            now = time.monotonic()
            self.world.play.combat.auras = {
                1: {0: (now, {"spell_id": 54216, "caster_guid": "9", "remaining_ms": 4000})},
                2: {0: (now, {"spell_id": 62305, "caster_guid": "2", "remaining_ms": 4000})},
            }
            return {"status": "executed"}

        self.world.casts.run.side_effect = cast
        result = masters_call._run(self.world, None, False, 1, 8)
        self.assertEqual(result["status"], "partially_applied")
        self.assertEqual(result["recipients"]["pet"]["status"], "applied")
        self.assertEqual(result["recipients"]["target"]["status"], "aura_unconfirmed")
