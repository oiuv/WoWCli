import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import paladin_hand as hand


CASTER, ALLY, GUEST = 10, 20, 30


class PaladinHandTests(unittest.TestCase):
    def setUp(self):
        play = Mock(known_spells={hand.PROTECTION, hand.SACRIFICE, hand.FREEDOM, hand.SALVATION}, spellbook_seen=True, pending_worldport=None)
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.talent_layout = SimpleNamespace(active_group=0, groups=[SimpleNamespace(glyph_ids=[0, 0])])
        play.objs = {guid: Mock(kind="player", combat_reach=1.5, entry=0, alive=Mock(return_value=True),
                                position=Mock(return_value=(10, 0, 0))) for guid in (CASTER, ALLY, GUEST)}
        play.me.return_value = play.objs[CASTER]
        play.combat.auras = {}
        play.combat.snapshot.side_effect = lambda guid: {
            "auras": [dict(aura, slot=slot) for slot, (_, aura) in play.combat.auras.get(guid, {}).items()],
            "aura_baseline_received": True,
        }
        play.combat.blocking_cooldown.return_value = None
        self.play = play
        self.world = SimpleNamespace(play=play, char_guid=CASTER, char_name="Paladin", map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: CASTER, casts=Mock(),
                                     client_catalog=SimpleNamespace(movement_impairing_auras={339: 1}),
                                     resolve_target={"Aly": ALLY, "Guest": GUEST}.get,
                                     party=SimpleNamespace(group={"members": [{"guid": str(ALLY), "name": "Aly"}]}))
        self.world.casts.run.return_value = {"status": "executed", "hits": [str(ALLY)]}

    def aura(self, guid, spell, stamp=1, source=CASTER, amounts=()):
        self.play.combat.auras.setdefault(guid, {})[spell] = (
            stamp, {"spell_id": spell, "caster_guid": str(source), "remaining_ms": 8000, "effect_amounts": amounts,
                    "flags": 16 if spell == 339 else 0, "effect_mask": 1, "stacks_or_charges": 0})

    def run_hand(self, action="protection", token="Aly", preview=False):
        return hand._run(self.world, action, token, preview, 2)

    def test_prior_forbearance_from_any_caster_blocks_protection(self):
        self.aura(ALLY, hand.FORBEARANCE, source=GUEST)
        result = self.run_hand()
        self.assertEqual(result["status"], "forbearance")
        self.assertEqual(result["forbearance"]["caster_guid"], str(GUEST))
        self.world.casts.run.assert_not_called()

    def test_protection_confirms_both_effects_from_the_requested_caster(self):
        def wait(ready, timeout, step):
            self.aura(ALLY, hand.PROTECTION)
            self.aura(ALLY, hand.FORBEARANCE, source=GUEST)
            self.assertFalse(ready())
            self.aura(ALLY, hand.FORBEARANCE, stamp=2)
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        result = self.run_hand()
        self.assertEqual(result["status"], "applied")
        self.assertEqual([aura["spell_id"] for aura in result["auras"]], [hand.PROTECTION, hand.FORBEARANCE])

    def test_old_sacrifice_aura_does_not_confirm_another_cast(self):
        self.aura(ALLY, hand.SACRIFICE)
        self.play._wait.side_effect = lambda ready, timeout, step: self.assertFalse(ready())
        result = self.run_hand(action="sacrifice")
        self.assertEqual(result["status"], "aura_unconfirmed")

    def test_sacrifice_preview_reports_the_glyph_and_never_casts(self):
        result = self.run_hand(action="sacrifice", preview=True)
        self.assertEqual(result["sacrifice_mode"], "damage_transfer")
        self.play.talent_layout.groups[0].glyph_ids[1] = hand.SACRIFICE_GLYPH
        result = self.run_hand(action="sacrifice", preview=True)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["sacrifice_mode"], "damage_reduction")
        self.play.talent_layout = None
        result = self.run_hand(action="sacrifice", preview=True)
        self.assertEqual(result["sacrifice_mode"], "unknown")
        self.world.casts.run.assert_not_called()

    def test_sacrifice_reports_the_amounts_observed_in_the_aura(self):
        def wait(ready, timeout, step):
            self.aura(ALLY, hand.SACRIFICE, amounts=[0.0, 0.0, -30.0])
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        result = self.run_hand(action="sacrifice")
        self.assertEqual(result["status"], "applied")
        self.assertEqual((result["damage_transfer_pct"], result["damage_reduction_pct"]), (0.0, 30.0))

    def test_protection_accepts_self_and_sacrifice_requires_a_teammate(self):
        self.assertEqual(self.run_hand(token="self", preview=True)["status"], "ready")
        self.assertEqual(self.run_hand(action="sacrifice", token="self")["status"], "self_target")
        self.assertEqual(self.run_hand(token="Guest")["status"], "outside_group")
        self.world.casts.run.assert_not_called()

    def test_hand_charges_follow_active_clemency_talent(self):
        self.world.spell_charges = Mock()
        charge = {"category_id": 1390, "consumed": 1, "base_max_charges": None,
                  "next_charge_remaining_ms": 24000, "source": "estimated"}
        self.world.spell_charges.snapshot.return_value = {"charges": [charge]}
        self.play.talent_layout.selected = ()
        ordinary = self.run_hand(action="freedom", preview=True)
        self.assertEqual(ordinary["status"], "cooldown")
        self.assertEqual(ordinary["charges"]["available"], 0)
        self.assertEqual(ordinary["cooldown"]["source"], "charges")
        self.assertEqual(self.run_hand(action="freedom")["status"], "cooldown")

        self.play.talent_layout.selected = (hand.CLEMENCY_TALENT,)
        clemency = self.run_hand(action="freedom", preview=True)
        self.assertEqual(clemency["status"], "ready")
        self.assertEqual(clemency["charges"]["available"], 1)
        self.world.casts.run.assert_not_called()

    def test_freedom_reports_only_confirmed_movement_removal(self):
        self.aura(ALLY, 339, source=GUEST)
        preview = self.run_hand(action="freedom", preview=True)
        self.assertEqual(preview["status"], "ready")
        self.assertEqual([aura["spell_id"] for aura in preview["movement_impairments_before"]], [339])
        self.world.casts.run.assert_not_called()

        def wait(ready, timeout, step):
            self.aura(ALLY, hand.FREEDOM)
            self.assertFalse(ready())
            del self.play.combat.auras[ALLY][339]
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        result = self.run_hand(action="freedom")
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["effect_evidence"], "aura_removed_after_cast")
        self.assertEqual([aura["spell_id"] for aura in result["removed_movement_impairments"]], [339])

    def salvation_creature(self):
        enemy = Mock(guid=99, entry=95, kind="unit", alive=Mock(return_value=True),
                     attackable=Mock(return_value=True), u64=Mock(return_value=ALLY))
        self.play.objs[99] = enemy
        self.play.me().u64.return_value = 99
        self.play.threat = SimpleNamespace(tables={99: SimpleNamespace(changed=0, victim=ALLY, values={ALLY: 500})})
        return enemy

    def test_salvation_watches_new_victim_without_reusing_threat_snapshot(self):
        enemy = self.salvation_creature()

        def wait(ready, timeout, step):
            if hand.SALVATION not in self.play.combat.auras.get(ALLY, {}):
                self.aura(ALLY, hand.SALVATION)
            else:
                enemy.u64.return_value = CASTER
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        result = hand._run(self.world, "salvation", "Aly", False, 2, against="@target", target_field=8)
        observed = result["threat_observation"]
        self.assertEqual(result["status"], "applied")
        self.assertEqual(observed["status"], "victim_changed")
        self.assertEqual(observed["victim_before_guid"], str(ALLY))
        self.assertEqual(observed["victim_during_guid"], str(CASTER))
        self.assertEqual(observed["threat_before"]["amount"], 500)
        self.assertIsNone(observed["threat_during"])

    def test_salvation_preview_does_not_cast_and_stale_threat_cannot_prove_a_change(self):
        self.salvation_creature()
        preview = hand._run(self.world, "salvation", "Aly", True, 2, against="@target", target_field=8)
        self.assertEqual(preview["status"], "ready")
        self.assertFalse(preview["request_sent"])
        self.assertEqual(preview["threat_observation"]["creature_guid"], "99")
        self.world.casts.run.assert_not_called()

        def wait(ready, timeout, step):
            self.aura(ALLY, hand.SALVATION)
            ready()

        self.play._wait.side_effect = wait
        result = hand._run(self.world, "salvation", "Aly", False, 2, against="@target", target_field=8)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["threat_observation"]["status"], "unconfirmed")
        self.assertIsNone(result["threat_observation"]["threat_during"])

    def test_salvation_uses_fresh_threat_victim_when_unit_target_lags(self):
        enemy = self.salvation_creature()

        def wait(ready, timeout, step):
            if hand.SALVATION not in self.play.combat.auras.get(ALLY, {}):
                self.aura(ALLY, hand.SALVATION)
            else:
                self.play.threat.tables[99] = SimpleNamespace(changed=1, victim=CASTER, values={ALLY: 0, CASTER: 92})
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        result = hand._run(self.world, "salvation", "Aly", False, 2, against="@target", target_field=8)
        observed = result["threat_observation"]
        self.assertEqual(observed["status"], "victim_changed")
        self.assertEqual(observed["victim_source"], "threat_update")
        self.assertEqual(observed["victim_during_guid"], str(CASTER))
        self.assertEqual(observed["threat_during"]["amount"], 0)
        self.assertEqual(enemy.u64.return_value, ALLY)

    def test_purity_collects_only_recipient_damage_while_its_aura_is_active(self):
        self.play.known_spells.add(hand.PURITY)
        self.play.objs[ALLY].guid = ALLY
        log = SimpleNamespace(sequence=1, events=[{
            "sequence": 1, "type": "damage", "target_guid": str(ALLY), "method": "spell", "absorbed": 0,
        }])
        self.world.combat_log = log

        def wait(ready, timeout, step):
            auras = self.play.combat.auras.setdefault(ALLY, {})
            if hand.PURITY not in auras:
                self.aura(ALLY, hand.PURITY, stamp=time.monotonic() - 1)
                self.assertTrue(ready())
                return
            log.events.extend([
                {"sequence": 2, "type": "damage", "target_guid": str(ALLY), "method": "spell", "absorbed": 0},
                {"sequence": 3, "type": "damage", "target_guid": str(ALLY), "method": "periodic", "absorbed": 380},
                {"sequence": 4, "type": "damage", "target_guid": str(GUEST), "method": "periodic", "absorbed": 0},
            ])
            log.sequence = 4
            self.assertFalse(ready())
            stamp, data = auras[hand.PURITY]
            auras[hand.PURITY] = (stamp + 1, dict(data, remaining_ms=data["remaining_ms"] - 1000))
            self.assertFalse(ready())
            del auras[hand.PURITY]
            log.events.append(
                {"sequence": 5, "type": "damage", "target_guid": str(ALLY), "method": "periodic", "absorbed": 0},
            )
            log.sequence = 5
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        result = hand._run(self.world, "purity", "Aly", False, 2, wait=5)
        self.assertEqual(result["status"], "applied")
        report = result["damage_observation"]
        self.assertEqual(report["end_reason"], "aura_ended")
        self.assertEqual([event["sequence"] for event in report["direct"]], [2])
        self.assertEqual([event["sequence"] for event in report["periodic"]], [3])
        self.assertEqual(report["periodic_absorbed"], 380)
