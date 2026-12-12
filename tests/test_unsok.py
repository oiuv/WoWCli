import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import unsok
from wowcli.gameplay.cast_control import SpellActivity


class UnsokTests(unittest.TestCase):
    def setUp(self):
        self.combat = SimpleNamespace(auras={}, power={1: {10: 65}}, power_seen_at={1: {10: 8}})
        self.player = SimpleNamespace(guid=1, health=21, max_health=100)
        self.monstrosity = SimpleNamespace(guid=2, entry=unsok.MONSTROSITY)
        self.play = SimpleNamespace(objs={1: self.player, 2: self.monstrosity}, combat=self.combat,
                                    cast_control=SimpleNamespace(active=None), _wait=Mock(),
                                    pending_worldport=None, is_dead=lambda: False, vehicle=False,
                                    flight=SimpleNamespace(airborne=False), on_taxi=lambda: False,
                                    nearest=Mock(return_value=None))
        self.world = SimpleNamespace(char_guid=1, map_id=unsok.MAP_ID, pos=(0, 0, 0), on_transport=False,
                                     play=self.play, casts=SimpleNamespace(run=Mock()),
                                     unsok_observations=unsok.Observations())

    def test_willpower_requires_packet_after_reshape(self):
        self.combat.auras[1] = {0: (9, {"spell_id": unsok.RESHAPE})}
        self.assertIsNone(unsok._willpower(self.world))
        self.combat.power_seen_at[1][10] = 10
        self.assertEqual(unsok._willpower(self.world), 65)
        self.combat.auras[1].clear()
        self.assertIsNone(unsok._willpower(self.world))

    def test_break_free_blocks_high_health_and_phase_three(self):
        self.assertEqual(unsok._break_free(self.world, lambda: 5)["status"], "health_above_threshold")
        self.player.health = 20
        boss = SimpleNamespace(guid=3, unit_flags=0x00080000)
        self.play.nearest.return_value = boss
        self.combat.auras[3] = {0: (0, {"spell_id": unsok.MUTATION})}
        self.assertFalse(unsok._break_available(self.world, 3))
        self.assertEqual(unsok._break_free(self.world, lambda: 5)["status"], "break_free_unavailable_in_phase_three")
        self.world.casts.run.assert_not_called()

    def test_struggle_requires_interrupt_not_just_skill_execution(self):
        self.combat.auras[1] = {0: (1, {"spell_id": unsok.RESHAPE})}
        bar = SpellActivity("cast", unsok.EXPLOSION, 0, 4000, time.monotonic() + 4)
        self.play.cast_control.active = bar
        self.world.casts.run.return_value = {"status": "executed"}
        self.assertEqual(unsok._struggle(self.world, lambda: 5)["status"], "interrupt_unconfirmed")
        self.world.casts.run.assert_called_with(self.world, unsok.STRUGGLE, None, 4.0)

    def test_monstrosity_read_bar_only_completes_from_matching_cast(self):
        observed = self.world.unsok_observations
        start = {"caster_guid": "2", "spell_id": unsok.EXPLOSION, "cast_sequence": 1, "cast_time_ms": 3000, "flags": 0}
        observed.observe_start(self.world, start)
        bar = observed.current(2)
        self.assertIsNotNone(bar)
        observed.observe_success(dict(start, caster_guid="1"))
        self.assertIsNone(bar.outcome)
        observed.observe_success(dict(start, cast_sequence=2))
        self.assertIsNone(bar.outcome)
        observed.observe_success(start)
        self.assertEqual(bar.outcome, "completed")
        self.assertIsNone(observed.current(2))
