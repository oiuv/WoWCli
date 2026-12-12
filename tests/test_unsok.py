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

    def _prepare_swap(self, *, target=4, channel_ms=1000):
        boss = SimpleNamespace(guid=3, entry=unsok.BOSS, unit_flags=0x80000, alive=lambda: True,
                               position=lambda: (5., 0., 0.), u64=Mock(return_value=target))
        ally = SimpleNamespace(guid=4, kind="player", alive=Mock(return_value=True), position=lambda: (4., 0., 0.))
        self.play.objs.update({3: boss, 4: ally})
        self.play.nearest.side_effect = lambda entry, *_a, **_kw: boss if entry == unsok.BOSS else None
        self.world.party = SimpleNamespace(group={"members": [{"guid": "4", "name": "Ari"}]})
        self.play.known_spells = {62124}
        self.world.set_selection = Mock()
        self.play.face = Mock()
        self.combat.blocking_cooldown = Mock(return_value=None)
        self.world.casts.run.return_value = {"status": "executed", "hits": ["3"]}
        self.combat.auras[4] = {0: (time.monotonic(), {"spell_id": unsok.RESHAPE_CHANNEL,
                                                       "remaining_ms": channel_ms, "caster_guid": "3"})}
        return boss, ally

    def test_swap_waits_for_late_channel_and_independent_confirmation(self):
        boss, _ = self._prepare_swap(channel_ms=2500)
        self.combat.power[4] = {10: 100}
        self.combat.power_seen_at[4] = {10: 0}
        pumps = []

        def advance(_seconds):
            pumps.append(None)
            if len(pumps) == 1:
                self.world.casts.run.assert_not_called()
                self.combat.auras[4][0][1]["remaining_ms"] = 1100
            elif len(pumps) == 2:
                self.world.casts.run.assert_called_once_with(self.world, 62124, 3, 3.)
                self.combat.auras[4] = {1: (time.monotonic(), {"spell_id": unsok.RESHAPE})}
                boss.u64.return_value = 1
            elif len(pumps) == 3:
                self.combat.power[4][10] = 99
                self.combat.power_seen_at[4][10] = time.monotonic()
            else:
                self.fail("did not recognize the fresh Willpower update")

        self.world.pump = advance
        result = unsok._swap(self.world, 99, lambda: 6.)
        self.assertEqual(result["status"], "tank_swap_confirmed")
        self.assertEqual(result["ally_willpower"], 99)
        self.assertEqual(result["ally_guid"], "4")
        self.assertEqual(len(pumps), 3)
        self.world.casts.run.assert_called_once()

    def test_distant_tank_is_taunted_after_scalpel_restores_target(self):
        boss, ally = self._prepare_swap()
        ally.position = lambda: (39., 0., 0.)

        def advance(_seconds):
            if 1 not in self.combat.auras[4]:
                self.world.casts.run.assert_not_called()
                self.combat.auras[4] = {1: (1, {"spell_id": unsok.RESHAPE})}
            else:
                self.world.casts.run.assert_called_once()
                boss.u64.return_value = 1
                self.combat.power[4] = {10: 99}
                self.combat.power_seen_at[4] = {10: 2}

        self.world.pump = advance
        result = unsok._swap(self.world, 99, lambda: 5.)
        self.assertEqual(result["status"], "tank_swap_confirmed")
        self.assertEqual(result["taunt_channel_ms"], 0)

    def test_taunt_receipt_does_not_prove_survival_or_aggro(self):
        boss, ally = self._prepare_swap()
        self.world.pump = lambda _s: setattr(ally.alive, "return_value", False)
        result = unsok._swap(self.world, 99, lambda: 6.)
        self.assertEqual(result["status"], "ally_dead")
        self.assertEqual(result["cast"]["status"], "executed")

    def test_current_tank_keeps_boss_without_redundant_taunt(self):
        self._prepare_swap(target=1)

        def transform(_seconds):
            self.combat.auras[4] = {1: (1, {"spell_id": unsok.RESHAPE})}
            self.combat.power[4] = {10: 99}
            self.combat.power_seen_at[4] = {10: 2}

        self.world.pump = transform
        result = unsok._swap(self.world, 99, lambda: 6.)
        self.assertEqual(result["status"], "tank_held")
        self.world.casts.run.assert_not_called()

    def test_swap_ignores_own_reshape_and_non_party_casts(self):
        self._prepare_swap()
        self.combat.auras[1] = self.combat.auras[4]
        self.assertEqual(unsok._swap(self.world, 99, lambda: 5.)["status"], "reshape_unconfirmed")
        self.combat.auras.pop(1)
        self.world.party.group = None
        result = unsok._swap(self.world, 99, lambda: 5.)
        self.assertEqual(result["status"], "teammate_required")
        self.world.casts.run.assert_not_called()

    def test_active_tank_steps_out_during_scalpel_and_waits_for_own_transformation(self):
        boss, _ = self._prepare_swap(target=1)
        self.combat.auras.clear()
        self.play.run_speed = lambda: 7.
        self.play.nav_path = Mock(side_effect=lambda _start, end, **kw: ([end], "ok"))
        self.play.walk_to = Mock(return_value="ok")

        def advance(_seconds):
            if not self.play.walk_to.called:
                boss.u64.return_value = (0xF13 << 52) | (unsok.SCALPEL << 32) | 9
            else:
                self.combat.auras[1] = {0: (1, {"spell_id": unsok.RESHAPE_CHANNEL})}

        def transform(_condition, *_args, **_kw):
            self.combat.auras[1] = {0: (10, {"spell_id": unsok.RESHAPE})}
            self.combat.power_seen_at[1][10] = 11

        self.world.pump = advance
        self.play._wait.side_effect = transform
        result = unsok._swap(self.world, 99, lambda: 6.)
        self.assertEqual(result["status"], "construct_ready")
        self.assertEqual(result["movement"], "ok")
        self.assertAlmostEqual(result["destination"][0], -29.5)
        self.play.walk_to.assert_called_once()
        self.world.casts.run.assert_not_called()

    def test_step_out_never_uses_an_incomplete_route(self):
        boss, _ = self._prepare_swap()
        self.play.nav_path = Mock(return_value=(None, "unavailable"))
        self.play.walk_to = Mock()
        self.assertEqual(unsok._move_out(self.world, boss, 99, lambda: 7.)["movement"], "route_unavailable")
        self.play.walk_to.assert_not_called()

    def test_swap_command_accepts_only_timeout(self):
        self.assertEqual(unsok._parse(["swap"]), ("swap", None, 35.))
        self.assertEqual(unsok._parse(["swap", "timeout=55"]), ("swap", None, 55.))
        for value in ("boss", "timeout=0", "timeout=inf"):
            with self.assertRaises(ValueError):
                unsok._parse(["swap", value])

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
