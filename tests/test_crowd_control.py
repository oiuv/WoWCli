import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import crowd_control as cc


CASTER, CREATURE = 10, 20
COMBAT = 0x80000


class CrowdControlTests(unittest.TestCase):
    def setUp(self):
        play = self.play = Mock(known_spells={118}, spellbook_seen=True, pending_worldport=None)
        self.unit = Mock(kind="unit", guid=CREATURE, entry=94, combat_reach=1.5, unit_flags=0,
                         position=Mock(return_value=(8, 0, 0)), alive=Mock(return_value=True),
                         attackable=Mock(return_value=True))
        play.objs = {CREATURE: self.unit}
        play.me.return_value = Mock(combat_reach=1.5)
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.combat.auras = {CREATURE: {}}
        play.combat.snapshot.side_effect = lambda guid: {
            "auras": [dict(aura, slot=slot) for slot, (_, aura) in play.combat.auras.get(guid, {}).items()],
            "aura_baseline_received": True,
        }
        play.combat.blocking_cooldown.return_value = None
        templates = Mock()
        templates.creature.return_value = {"type": 7, "name": "Cutpurse"}
        self.world = SimpleNamespace(play=play, char_guid=CASTER, map_id=0, pos=(0, 0, 0), client_catalog=None,
                                     _mguid=lambda: CASTER, quest_discovery=templates, casts=Mock())
        self.world.casts.run.return_value = {"status": "executed", "spell_id": 118, "hits": [str(CREATURE)]}

    def aura(self, stamp, caster=CASTER, remaining_ms=8000, spell=118):
        self.play.combat.auras[CREATURE][2] = (stamp, {
            "spell_id": spell, "caster_guid": str(caster), "remaining_ms": remaining_ms,
        })

    def test_cast_needs_fresh_aura_from_this_caster(self):
        self.aura(1)

        def wait(check, timeout, step):
            self.assertFalse(check())
            self.aura(2, caster=99)
            self.assertFalse(check())
            self.aura(3)
            self.assertTrue(check())

        self.play._wait.side_effect = wait
        with patch.object(cc.spell_requirements, "form_requirements", return_value={"status": "none"}):
            result = cc._cast(self.world, self.unit, False, 2, COMBAT)
        self.assertEqual(result["status"], "controlled")
        self.assertEqual(result["aura"]["caster_guid"], str(CASTER))

    def test_sap_checks_combat_stealth_and_creature_type(self):
        self.play.known_spells = {6770}
        self.unit.unit_flags = COMBAT
        self.assertEqual(cc._cast(self.world, self.unit, False, 2, COMBAT)["status"], "target_in_combat")
        self.unit.unit_flags = 0
        with patch.object(cc.spell_requirements, "form_requirements", return_value={"status": "unmet"}):
            self.assertEqual(cc._cast(self.world, self.unit, False, 2, COMBAT)["status"], "stealth_required")
        self.world.quest_discovery.creature.return_value = {"type": 6}
        with patch.object(cc.spell_requirements, "form_requirements", return_value={"status": "met"}):
            self.assertEqual(cc._cast(self.world, self.unit, True, 2, COMBAT)["status"], "invalid_creature_type")
        self.world.casts.run.assert_not_called()

    def test_watch_waits_for_removal_even_if_estimated_duration_reached_zero(self):
        self.aura(1, remaining_ms=0, spell=51514)
        self.assertEqual(cc._state(self.world, self.unit, None)["status"], "controlled")
        self.assertEqual(cc._state(self.world, self.unit, 1)["status"], "timed_out")

        def wait(check, timeout, step):
            self.assertFalse(check())
            self.play.combat.auras[CREATURE].clear()
            self.assertTrue(check())

        self.play._wait.side_effect = wait
        self.assertEqual(cc._state(self.world, self.unit, 1)["status"], "ended")
        self.world.casts.run.assert_not_called()

    def test_shaman_selects_control_by_creature_type(self):
        self.play.known_spells = {cc.HEX, cc.BIND_ELEMENTAL}
        with patch.object(cc.spell_requirements, "form_requirements", return_value={"status": "none"}):
            hex_result = cc._cast(self.world, self.unit, True, 2, COMBAT)
            self.world.quest_discovery.creature.return_value = {"type": 4}
            bind_result = cc._cast(self.world, self.unit, True, 2, COMBAT)
            wrong = cc._cast(self.world, self.unit, True, 2, COMBAT, requested_spell=cc.HEX)
            self.world.quest_discovery.creature.return_value = {}
            unknown = cc._cast(self.world, self.unit, True, 2, COMBAT)
        self.assertEqual((hex_result["status"], hex_result["spell_id"]), ("ready", cc.HEX))
        self.assertEqual((bind_result["status"], bind_result["spell_id"]), ("ready", cc.BIND_ELEMENTAL))
        self.assertEqual(wrong["status"], "invalid_creature_type")
        self.assertEqual(unknown["status"], "creature_type_unconfirmed")
        self.world.casts.run.assert_not_called()

    def test_banish_reports_the_existing_aura_without_recasting(self):
        self.play.known_spells = {cc.BANISH}
        self.world.quest_discovery.creature.return_value = {"type": 3}
        self.aura(1, spell=cc.BANISH)
        with patch.object(cc.spell_requirements, "form_requirements", return_value={"status": "none"}):
            result = cc._cast(self.world, self.unit, False, 2, COMBAT)
        self.assertEqual(result["status"], "already_banished")
        self.assertFalse(result["request_sent"])
        self.world.casts.run.assert_not_called()

    def test_fear_reports_the_triggered_effect_and_glyph_preview(self):
        self.play.known_spells = {cc.FEAR}
        self.play.talent_layout = SimpleNamespace(
            active_group=0, groups=[SimpleNamespace(glyph_ids=(cc.GLYPH_OF_FEAR_ID,))])
        self.world.casts.run.return_value = {"status": "executed", "spell_id": cc.FEAR, "hits": [str(CREATURE)]}

        def wait(check, timeout, step):
            self.aura(1, spell=cc.FEAR)
            self.assertFalse(check())
            self.aura(2, caster=99, spell=130616)
            self.assertFalse(check())
            self.aura(3, spell=130616)
            self.assertTrue(check())

        self.play._wait.side_effect = wait
        with patch.object(cc.spell_requirements, "form_requirements", return_value={"status": "none"}):
            preview = cc._cast(self.world, self.unit, True, 2, COMBAT)
            actual = cc._cast(self.world, self.unit, False, 2, COMBAT)
        self.assertEqual((preview["status"], preview["expected_fear_mode"]), ("ready", "trembling_in_place"))
        self.assertFalse(preview["request_sent"])
        self.assertEqual((actual["status"], actual["aura"]["spell_id"]), ("controlled", 130616))
        self.assertEqual(actual["aura"]["fear_mode"], "trembling_in_place")
        self.assertEqual(cc._state(self.world, self.unit, None)["auras"], [actual["aura"]])

    def test_fear_parent_hit_without_aura_is_unconfirmed(self):
        self.play.known_spells = {cc.FEAR}
        self.play.talent_layout = None
        self.world.casts.run.return_value = {"status": "executed", "spell_id": cc.FEAR, "hits": [str(CREATURE)]}

        def wait(check, timeout, step):
            self.aura(1, spell=cc.FEAR)
            self.assertFalse(check())

        self.play._wait.side_effect = wait
        with patch.object(cc.spell_requirements, "form_requirements", return_value={"status": "none"}):
            result = cc._cast(self.world, self.unit, False, 2, COMBAT)
        self.assertEqual(result["status"], "aura_unconfirmed")
        self.assertNotIn("aura", result)

    def test_batch_budget_accounts_for_multiple_control_waits(self):
        args = SimpleNamespace(hold=0)
        step = "crowd-control-state 20 wait=64"
        self.assertGreater(cli._session_budget(args, [step, step]), 2 * 64)
