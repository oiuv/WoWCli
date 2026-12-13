import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.client_data import RuneCost
from wowcli.gameplay import rotation


class RotationTests(unittest.TestCase):
    def setUp(self):
        self.world = SimpleNamespace(char_guid=12, cast=Mock())
        self.world.play = self.play = cli.PlayState(self.world)
        self.world.client_catalog = SimpleNamespace(
            spell_power=Mock(side_effect=FileNotFoundError), spell_category_recovery=Mock(return_value=None),
        )
        self.play.objs[12] = cli.TrackedObject(12, 4)
        self.play.me().fields[cli.UF_UNIT_POWER] = 700
        self.target = cli.TrackedObject(24, 3)
        self.target.fields[cli.UF_UNIT_MAX_HEALTH] = 100
        self.play._cast_result = Mock(return_value=None)

    def test_each_class_uses_a_fallback_until_the_realm_marks_the_target(self):
        for cls, finisher, fallback in ((1, 5308, 78), (2, 24275, 879), (3, 53351, 3044)):
            with self.subTest(cls=cls):
                self.play.char_class = cls
                self.play.known_spells = {finisher, fallback}
                self.play.gcd_until = 0.
                self.target.fields[cli.UF_UNIT_HEALTH] = 20
                self.target.fields[cli.UF_UNIT_AURA_STATE] = 4
                self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", fallback))
                self.assertNotIn(finisher, self.play.spell_cd)
                self.play.gcd_until = 0.
                self.target.fields[cli.UF_UNIT_HEALTH] = 18
                self.target.fields[cli.UF_UNIT_AURA_STATE] = 6
                self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", finisher))

    def test_only_the_corresponding_active_effect_relaxes_the_target_requirement(self):
        for spell, buff, bit in ((5308, 144442, 1), (24275, 31884, 4)):
            aura = {"spell_id": buff, "effect_mask": bit, "remaining_ms": 2000}
            active = {1: (time.monotonic(), aura)}
            self.assertTrue(rotation.target_ready(spell, 0, active))
            self.assertFalse(rotation.target_ready(53351, 0, active))
            self.assertFalse(rotation.target_ready(spell, 0, {1: (time.monotonic() - 3, aura)}))
            aura["effect_mask"] = 2
            self.assertFalse(rotation.target_ready(spell, 0, active))

    def test_missing_state_does_not_create_rejected_casts_or_a_local_cooldown(self):
        self.play.char_class = 1
        self.play.known_spells = {5308}
        self.target.fields[cli.UF_UNIT_HEALTH] = 19
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.world.cast.assert_not_called()
        self.assertNotIn(5308, self.play.spell_cd)
        self.play.combat.auras[12] = {2: (time.monotonic(), {
            "spell_id": 144442, "effect_mask": 1, "remaining_ms": 8000,
        })}
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 5308))

    def test_judgment_needs_a_seal_and_victory_rush_needs_its_actual_proc(self):
        for cls, spell, flag, other in ((1, 34428, 512, 16), (2, 20271, 16, 512)):
            with self.subTest(cls=cls):
                self.play.char_class = cls
                self.play.known_spells = {spell}
                self.play.gcd_until = 0.
                self.play.me().fields[cli.UF_UNIT_AURA_STATE] = other
                self.assertIsNone(self.play.rotation_step(self.target, 3.))
                self.assertNotIn(spell, self.play.spell_cd)
                self.play.me().fields[cli.UF_UNIT_AURA_STATE] |= flag
                self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", spell))
                self.play.spell_cd.clear()
                self.play.gcd_until = 0.
                self.play.me().fields[cli.UF_UNIT_AURA_STATE] = 0
                self.assertIsNone(self.play.rotation_step(self.target, 3.))

    def test_no_seal_skips_judgment_without_delaying_unrestricted_spells(self):
        self.play.char_class = 2
        self.play.known_spells = {20271, 879}
        self.assertEqual(self.play.rotation_step(self.target, 15.), ("cast", 879))
        self.world.cast.assert_called_once_with(879, self.target.guid)

    def test_stunned_fighter_waits_then_resumes_without_a_failed_spell_delay(self):
        player = self.play.me()
        player.fields.update({cli.UF_UNIT_FLAGS: cli.UNIT_FLAG_STUNNED, cli.UF_UNIT_HEALTH: 99})
        self.play.char_class = 6
        self.play.known_spells = {45477}
        self.play.objs[self.target.guid] = self.target
        self.target.fields[cli.UF_UNIT_HEALTH] = 100
        self.target.pos, self.world.pos = (1., 1., 1.), (0., 0., 0.)
        self.play.face = Mock()
        self.play.pet_attack = Mock()
        self.world.attack = Mock()
        self.world.set_selection = Mock()

        def update(_):
            if player.unit_flags & cli.UNIT_FLAG_STUNNED:
                self.world.attack.assert_not_called()
                self.world.cast.assert_not_called()
                self.assertEqual(self.play.spell_cd, {})
                player.fields[cli.UF_UNIT_FLAGS] = cli.UNIT_FLAG_IN_COMBAT
            else:
                self.target.fields[cli.UF_UNIT_HEALTH] = 0

        self.world.pump = Mock(side_effect=update)
        self.assertEqual(self.play.fight("kill", [], self.target.guid, 10), "dead")
        self.assertEqual(self.world.pump.call_count, 2)
        self.world.cast.assert_called_once_with(45477, self.target.guid)

    def test_fear_and_confusion_block_warrior_approach_opener_and_attack(self):
        player = self.play.me()
        player.fields[cli.UF_UNIT_HEALTH] = 99
        self.play.char_class = 1
        self.play.known_spells = {100, 6673}
        self.play.objs[self.target.guid] = self.target
        self.target.fields[cli.UF_UNIT_HEALTH] = 100
        self.target.pos, self.world.pos = (13., 1., 1.), (0., 0., 0.)
        self.play.face, self.play.walk_to, self.world.attack = Mock(), Mock(), Mock()
        self.world.pump = Mock()
        for flag in (rotation.UNIT_FLAG_FLEEING, rotation.UNIT_FLAG_CONFUSED):
            player.fields[cli.UF_UNIT_FLAGS] = flag
            self.world.pump.reset_mock()
            self.assertEqual(self.play.fight("kill", [], self.target.guid, 10,
                                             abort_fn=lambda: self.world.pump.called), "abort")
            self.play.face.assert_not_called()
            self.play.walk_to.assert_not_called()
            self.world.cast.assert_not_called()
            self.world.attack.assert_not_called()

    def test_each_exit_cancels_the_automatic_repeat_owned_by_that_fight(self):
        self.world.cancel_auto_repeat = Mock()
        for outcome in ("dead", "gone", "died", "evade", "abort", "tapped", "yielded"):
            with self.subTest(outcome=outcome):
                self.play._fight_target = Mock(return_value=outcome)
                self.play.auto_shot.add(self.target.guid)
                self.assertEqual(self.play.fight("kill", [], self.target.guid, 10), outcome)
                self.world.cancel_auto_repeat.assert_called_once_with()
                self.world.cancel_auto_repeat.reset_mock()
                self.assertFalse(self.play.auto_shot)
                self.play.fight("kill", [], self.target.guid, 10)
                self.world.cancel_auto_repeat.assert_not_called()

    def test_timeout_during_initial_auto_cast_also_cancels_it(self):
        self.world.cancel_auto_repeat = Mock()
        self.play.char_class = 3
        self.play.known_spells = {75}
        self.play._cast_result.side_effect = cli._ActionDeadlineExceeded
        self.play._fight_target = lambda *args, **kwargs: self.play.rotation_step(self.target, 10.)
        with self.assertRaises(cli._ActionDeadlineExceeded):
            self.play.fight("kill", [], self.target.guid, 10)
        self.world.cast.assert_called_once_with(75, self.target.guid)
        self.world.cancel_auto_repeat.assert_called_once_with()
        self.assertFalse(self.play.auto_shot)

    def test_failed_auto_spell_is_cancelled_only_once_and_can_be_retried(self):
        self.world.cancel_auto_repeat = Mock()
        self.play.char_class = 3
        self.play.known_spells = {75}
        self.play._cast_result.return_value = 13
        self.play._fight_target = lambda *args, **kwargs: self.play.rotation_step(self.target, 14.)
        self.assertEqual(self.play.fight("kill", [], self.target.guid, 10), ("fail", 75, 13))
        self.world.cancel_auto_repeat.assert_called_once_with()
        self.assertFalse(self.play.auto_shot)
        self.play._cast_result.return_value = None
        self.play.gcd_until = self.play.spell_cd[75] = 0
        self.assertEqual(self.play.fight("kill", [], self.target.guid, 10), ("cast", 75))
        self.assertEqual(self.world.cancel_auto_repeat.call_count, 2)
        self.assertFalse(self.play.auto_shot)

    def test_hunter_uses_steady_shot_and_resumes_arcane_shot_at_exact_cost(self):
        self.play.char_class = 3
        self.play.known_spells = {3044, 56641}
        self.world.client_catalog.spell_power.side_effect = lambda spell, cls: (
            (0, 2, 30, 0., ()) if spell == 3044 else None)
        fields = self.play.me().fields
        fields[cli.UF_UNIT_MAX_POWER] = 100
        fields[cli.UF_UNIT_POWER] = 29
        self.assertEqual(self.play.rotation_step(self.target, 14.), ("cast", 56641))
        self.assertNotIn(3044, self.play.spell_cd)
        self.play.gcd_until = 0.
        fields[cli.UF_UNIT_POWER] = 30
        self.assertEqual(self.play.rotation_step(self.target, 14.), ("cast", 3044))

    def test_mana_cost_uses_current_modifier_without_backoff_when_short(self):
        self.play.char_class = 2
        self.play.known_spells = {35395}
        lookup = self.world.client_catalog.spell_power
        lookup.side_effect = None
        lookup.return_value = (0, 0, 0, 15., (47,))
        self.play.me().fields.update({cli.UF_UNIT_POWER: 1800, cli.UF_UNIT_MAX_POWER: 60000,
                                      cli.UF_OBJECT_END + 0x076: 60000})
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.world.cast.assert_not_called()
        self.assertNotIn(35395, self.play.spell_cd)
        self.play.combat.spell_costs.multipliers[47] = .19999998807907104
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 35395))
        lookup.assert_called_once_with(35395, 2)

    def test_unknown_mana_or_missing_client_tables_keep_the_spell_available(self):
        self.play.char_class = 2
        self.play.known_spells = {35395, 20271}
        self.play.me().fields.pop(cli.UF_UNIT_POWER)
        self.play.me().fields.update({cli.UF_UNIT_MAX_POWER: 60000,
                                      cli.UF_OBJECT_END + 0x076: 60000,
                                      cli.UF_UNIT_AURA_STATE: 16})
        self.world.client_catalog.spell_power.side_effect = [(0, 0, 0, 15., (47,)), FileNotFoundError]
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 35395))
        self.play.gcd_until = 0.
        self.play.me().fields[cli.UF_UNIT_POWER] = 1
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 20271))

    def test_death_knight_falls_back_to_runic_power_then_uses_recharged_runes(self):
        self.play.char_class = 6
        self.play.known_spells = {45477, 49143}
        fields = self.play.me().fields
        fields[cli.UF_UNIT_MAX_POWER] = 1000
        fields[cli.UF_UNIT_POWER] = 300
        self.world.client_catalog.spell_power.side_effect = lambda spell, cls: (
            RuneCost((0, 0, 1, 0), 100, ()) if spell == 45477 else (0, 6, 350, 0., ()))
        # The first cast can start before any rune update arrives.
        self.assertTrue(rotation.power_ready(self.world, 45477, cli.UF_OBJECT_END))
        self.world.emit = Mock()
        runes = self.play.runes
        runes.types[0] = 3
        runes.observe_cast(self.world, {"caster_guid": "12", "spell_id": 45477, "cast_sequence": 1,
                                        "runes": {"before_mask": 15, "after_mask": 14,
                                                  "readiness": [0, 255, 255, 255, 90, 0]}})
        runes.delays = [9000, 0, 0, 0, 6000, 16000]
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.world.cast.assert_not_called()
        self.assertEqual(self.play.spell_cd, {})
        fields[cli.UF_UNIT_POWER] = 350
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 49143))
        self.assertNotIn(45477, self.play.spell_cd)
        self.play.gcd_until = 0.
        runes.delays[0] = 0
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 45477))

    def test_holy_power_waits_for_three_points_but_uses_a_free_verdict(self):
        self.play.char_class = 2
        self.play.known_spells = {85256}
        lookup = self.world.client_catalog.spell_power
        lookup.side_effect = None
        lookup.return_value = (1, 9, 3, 0., (77,))
        fields = self.play.me().fields
        fields[cli.UF_UNIT_MAX_POWER + 1] = 5
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        fields[cli.UF_UNIT_POWER + 1] = 2
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.assertNotIn(85256, self.play.spell_cd)
        fields[cli.UF_UNIT_POWER + 1] = 3
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 85256))
        self.play.gcd_until = 0.
        self.play.spell_cd.clear()
        fields[cli.UF_UNIT_POWER + 1] = 0
        self.play.combat.spell_costs.multipliers[77] = 0.
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 85256))

    def test_monk_uses_current_chi_and_energy_instead_of_counting_jabs(self):
        self.play.char_class = 10
        self.play.known_spells = {100780, 100784, 100787}
        self.world.client_catalog.spell_power.side_effect = lambda spell, cls: {
            100780: (1, 3, 40, 0., (2,)), 100784: (4, 12, 2, 0., (4,)), 100787: (4, 12, 1, 0., (10,))
        }[spell]
        fields = self.play.me().fields
        fields[cli.UF_UNIT_MAX_POWER + 1] = 100
        fields[cli.UF_UNIT_MAX_POWER + 4] = 4
        fields[cli.UF_UNIT_POWER + 1] = 39
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.assertFalse(self.play.spell_cd)
        fields[cli.UF_UNIT_POWER + 1] = 40
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 100780))
        fields[cli.UF_UNIT_POWER + 1] = 0
        for chi, expected in ((2, 100784), (1, 100787), (0, None)):
            self.play.gcd_until = 0.
            self.play.spell_cd.clear()
            fields[cli.UF_UNIT_POWER + 4] = chi
            result = self.play.rotation_step(self.target, 3.)
            self.assertEqual(result, ("cast", expected) if expected else None)
        self.play.combat.spell_costs.multipliers[4] = 0.
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 100784))

    def test_rogue_checks_combo_target_owner_and_energy_before_a_finisher(self):
        self.play.char_class = 4
        self.play.known_spells = {2098, 1752}
        self.world.client_catalog.spell_power.side_effect = lambda spell, cls: (
            1, 3, {2098: 35, 1752: 50}[spell], 0., (17,))
        fields = self.play.me().fields
        fields[cli.UF_UNIT_MAX_POWER + 1] = 100
        fields[cli.UF_UNIT_POWER + 1] = 50
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 1752))
        self.play.gcd_until = 0.
        self.play.spell_cd.clear()
        fields[cli.UF_UNIT_POWER + 1] = 35
        for points in (None, (12, 23, 4), (25, 24, 5), (12, 24, 0)):
            self.play.combo_points.latest = points
            self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.assertFalse(self.play.spell_cd)
        self.play.combo_points.latest = (12, 24, 2)
        fields[cli.UF_UNIT_POWER + 1] = 34
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        fields[cli.UF_UNIT_POWER + 1] = 35
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 2098))

    def test_dispatch_uses_its_own_health_threshold_and_blindside_effect(self):
        self.play.char_class = 4
        self.play.known_spells = {111240, 1329, 1752}
        catalog = self.world.client_catalog
        catalog.learned_replacements = {1752: [(111240, "specialization")]}
        catalog.has_spell = lambda _: True
        self.target.fields[cli.UF_UNIT_AURA_STATE] = 2
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 1329))
        self.assertNotIn(111240, self.play.spell_cd)
        self.play.gcd_until = 0.
        self.play.spell_cd.clear()
        self.target.fields[cli.UF_UNIT_AURA_STATE] = 1 << 12
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 111240))
        self.assertFalse(rotation.target_ready(5308, 1 << 12, {}))
        self.target.fields[cli.UF_UNIT_AURA_STATE] = 0
        self.play.gcd_until = 0.
        self.play.spell_cd.clear()
        buff = {"spell_id": 121153, "effect_mask": 3, "remaining_ms": 2000}
        self.play.combat.auras[12] = {1: (time.monotonic(), buff)}
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 111240))
        self.assertFalse(rotation.target_ready(111240, 0, {1: (time.monotonic() - 3, buff)}))
        buff["effect_mask"] = 2
        self.assertFalse(rotation.target_ready(111240, 0, self.play.combat.auras[12]))

    def test_envenom_requires_the_same_target_even_when_the_spell_is_free(self):
        self.play.char_class = 4
        self.play.known_spells = {2098, 32645}
        catalog = self.world.client_catalog
        catalog.learned_replacements = {2098: [(32645, "specialization")]}
        catalog.has_spell = lambda _: True
        catalog.spell_power.side_effect = lambda *_: (1, 3, 35, 0., (23,))
        fields = self.play.me().fields
        fields[cli.UF_UNIT_MAX_POWER + 1] = 100
        fields[cli.UF_UNIT_POWER + 1] = 0
        self.play.combat.spell_costs.multipliers[23] = 0.
        self.play.combo_points.latest = (12, 23, 5)
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.play.combo_points.latest = (12, 24, 1)
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 32645))
        self.world.cast.assert_called_once_with(2098, 24)

    def test_monk_chi_threshold_without_tables(self):
        self.play.char_class = 10
        self.play.known_spells = {100780, 100784, 100787}
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 100780))
        self.play.gcd_until = 0.
        self.play.me().fields[cli.UF_UNIT_POWER + 4] = 2
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 100784))

    def test_expel_harm_uses_own_guid_health_power_and_recovery(self):
        self.play.char_class = 10
        self.play.known_spells = {115072}
        self.world.client_catalog.spell_power.side_effect = lambda *_: (0, 0, 7500, 0., ())
        fields = self.play.me().fields
        fields[cli.UF_UNIT_MAX_HEALTH] = 100
        fields[cli.UF_UNIT_HEALTH] = 50
        fields[cli.UF_UNIT_MAX_POWER] = 300000
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        fields[cli.UF_UNIT_POWER] = 7500
        fields[cli.UF_UNIT_HEALTH] = 55
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        fields[cli.UF_UNIT_HEALTH] = 54
        self.play.combat.blocking_cooldown = Mock(return_value={"remaining_ms": 500})
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.play.combat.blocking_cooldown.return_value = None
        before = time.time()
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 115072))
        self.world.cast.assert_called_once_with(115072, 12)
        self.assertGreaterEqual(self.play.spell_cd[115072], before + 15)

    def thunder_clap(self):
        self.play.char_class = 1
        self.play.known_spells = {6343}
        self.world.pos = (20., 4., 3.)
        self.play.attackers = lambda: [SimpleNamespace(position=lambda: self.world.pos) for _ in range(2)]
        self.play.me().fields[cli.UF_UNIT_MAX_POWER] = 1000

    def test_thunder_clap_preserves_rage_floor_without_tables(self):
        self.thunder_clap()
        self.play.me().fields[cli.UF_UNIT_POWER] = 199
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.world.cast.assert_not_called()
        self.assertNotIn(6343, self.play.spell_cd)
        self.play.me().fields[cli.UF_UNIT_POWER] = 200
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 6343))
        self.world.cast.assert_called_once_with(6343)

    def test_thunder_clap_consumes_less_rage_with_a_modifier(self):
        self.thunder_clap()
        lookup = self.world.client_catalog.spell_power
        lookup.side_effect = None
        lookup.return_value = (0, 1, 200, 0., (7,))
        self.play.me().fields[cli.UF_UNIT_POWER] = 100
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.play.combat.spell_costs.flat[7] = -100.
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 6343))

    def test_free_execute_still_requires_the_target_state_or_override(self):
        self.play.char_class = 1
        self.play.known_spells = {5308}
        lookup = self.world.client_catalog.spell_power
        lookup.side_effect = None
        lookup.return_value = (0, 1, 300, 0., (29,))
        self.play.me().fields.update({cli.UF_UNIT_POWER: 0, cli.UF_UNIT_MAX_POWER: 1000})
        self.play.combat.spell_costs.multipliers[29] = 0.
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.target.fields[cli.UF_UNIT_AURA_STATE] = 2
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 5308))

    def test_shared_category_skips_sibling_until_expiry(self):
        self.play.char_class = 2
        self.play.known_spells = {35395, 53595, 879}
        self.world.client_catalog.spell_category_recovery.side_effect = {
            35395: (1264, 4500), 53595: (1264, 4500), 879: None,
        }.get
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 35395))
        self.assertEqual(self.play.spell_cd[53595], self.play.spell_cd[35395])
        self.play.gcd_until = 0.
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 879))
        self.play.gcd_until = 0.
        self.play.spell_cd[53595] = time.time() - 1
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 53595))

    def test_replaced_dot_uses_one_timer_and_the_replacement_cast_time(self):
        self.play.char_class = 9
        self.play.known_spells = {172, 348, 29722, 686}
        self.world.client_catalog.learned_replacements = {
            172: [(348, "specialization")], 686: [(29722, "specialization")]}
        self.world.client_catalog.has_spell = lambda _: True
        self.assertEqual(list(rotation.rotation_actions(self.play)),
                         [(172, 348, "dot", 1.5, 15), (29722, 29722, "r", 2.0, 1.5)])
        self.assertEqual(self.play.rotation_step(self.target, 8.), ("cast", 348))
        self.world.cast.assert_called_once_with(172, self.target.guid)
        self.assertEqual(self.play._cast_result.call_args.args[2:], (1.85, 172))
        self.assertIn((348, self.target.guid), self.play.dot_until)
        self.play.gcd_until = 0.
        self.assertEqual(self.play.rotation_step(self.target, 8.), ("cast", 29722))
        self.play.gcd_until = 0.
        self.assertIsNone(self.play.rotation_step(self.target, 8.))
        self.play.known_spells.remove(348)
        self.assertEqual(self.play.rotation_step(self.target, 8.), ("cast", 172))

    def test_rotation_defers_during_both_casts_and_channels_without_a_permanent_lock(self):
        self.play.char_class = 9
        self.play.known_spells = {686}
        for kind in ("cast", "channel"):
            self.play.cast_control._start(kind, 172, 1, 2000)
            self.assertIsNone(self.play.rotation_step(self.target, 8.))
            self.assertFalse(self.play.spell_cd)
            self.world.cast.assert_not_called()
        self.play.cast_control.active.ends_at = time.monotonic() - .1
        self.assertEqual(self.play.rotation_step(self.target, 8.), ("cast", 686))

    def test_rotation_reports_the_failure_of_either_requested_or_replacement_spell(self):
        for failed in (172, 348):
            self.play.cast_fail = [(15., 172, 50), (21., 788, 88), (22., failed, 70)]
            self.assertEqual(cli.PlayState._cast_result(self.play, 348, 20., 0., 172), 70)

    def test_shocks_share_six_seconds_without_copying_the_dot_delay(self):
        self.play.char_class = 7
        self.play.known_spells = {8050, 8042}
        self.world.client_catalog.spell_category_recovery.return_value = (19, 6000)
        refresh = next(delay for spell, _, _, delay in rotation.CLASS_ROTATIONS[7] if spell == 8050)
        rotation.start_cooldown(self.play, 8050, 20., refresh)
        self.assertEqual(self.play.spell_cd, {8050: 20. + refresh, 8042: 26.})
        rotation.start_cooldown(self.play, 8042, 27., 6.)
        self.assertEqual(self.play.spell_cd[8050], 20. + refresh)

    def test_failed_cast_and_missing_tables_do_not_lock_a_sibling(self):
        self.play.char_class = 2
        self.play.known_spells = {35395, 53595}
        self.world.client_catalog.spell_category_recovery.side_effect = FileNotFoundError
        self.play._cast_result.return_value = 88
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("fail", 35395, 88))
        self.world.client_catalog.spell_category_recovery.assert_not_called()
        self.assertNotIn(53595, self.play.spell_cd)
        self.play._cast_result.return_value = None
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 53595))
        self.assertIn(53595, self.play.spell_cd)

    def test_battle_shout_reserves_the_global_cooldown_only_on_success(self):
        self.play.char_class = 1
        self.play.known_spells = {6673, 78}
        self.play._cast_result.return_value = 70
        rotation.warrior_opener(self.play, self.target, 3., opening=True)
        self.assertLessEqual(self.play.gcd_until, time.time())
        self.play._cast_result.return_value = None
        rotation.warrior_opener(self.play, self.target, 3., opening=True)
        self.assertEqual(self.play.gcd_until, self.play._bshout_t + 1.5)
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.play.gcd_until = 0.
        self.assertEqual(self.play.rotation_step(self.target, 3.), ("cast", 78))

    def test_individual_cooldown_is_timed_from_release_in_either_packet_order(self):
        self.play.char_class = 7
        self.world.client_catalog.spell_recovery_ms = Mock(return_value=8000)
        rotation.finish_cast(self.play, 51505, 102.)
        rotation.start_cooldown(self.play, 51505, 100., 8.)
        self.assertEqual(self.play.spell_cd[51505], 110.)
        rotation.start_cooldown(self.play, 51505, 111., 8.)
        rotation.finish_cast(self.play, 51505, 113.4)
        self.assertAlmostEqual(self.play.spell_cd[51505], 121.4)

    def test_completed_cast_does_not_add_a_second_global_delay_to_filler(self):
        self.play.char_class = 7
        lookup = self.world.client_catalog.spell_recovery_ms = Mock(return_value=0)
        rotation.start_cooldown(self.play, 403, 200., 1.5)
        rotation.finish_cast(self.play, 403, 202.)
        rotation.finish_cast(self.play, 99999, 202.)
        lookup.assert_called_once_with(403)
        self.assertEqual(self.play.spell_cd, {403: 201.5})
        lookup.side_effect = FileNotFoundError
        rotation.start_cooldown(self.play, 51505, 300., 8.)
        rotation.finish_cast(self.play, 51505, 302.)
        self.assertEqual(self.play.spell_cd[51505], 308.)

    def test_target_eligibility_preserves_the_rage_check(self):
        self.play.char_class = 1
        self.play.known_spells = {5308}
        self.target.fields[cli.UF_UNIT_AURA_STATE] = 2
        self.play.me().fields[cli.UF_UNIT_POWER] = 0
        self.assertIsNone(self.play.rotation_step(self.target, 3.))
        self.world.cast.assert_not_called()
