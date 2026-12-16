import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import burning_rush


class BurningRushTests(unittest.TestCase):
    def test_observation_records_final_health_loss_when_the_aura_ends_at_low_health(self):
        player = SimpleNamespace(health=8000, max_health=100000)

        def wait(collect, timeout, step):
            self.assertFalse(collect())
            player.health = 4000
            self.assertTrue(collect())

        world = SimpleNamespace(play=SimpleNamespace(_wait=wait))
        with patch.object(burning_rush.auras, "active_self_aura", side_effect=[object(), None]):
            result = burning_rush._observe(world, player, 2, lambda: True)

        self.assertEqual(result["end_reason"], "ended_at_low_health")
        self.assertEqual([row["delta"] for row in result["health_changes"]], [-4000])
