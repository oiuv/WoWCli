import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import group_healing as healing, spirit_shell


CASTER, ANCHOR, SAME_GROUP, OTHER_GROUP, OUTSIDER = 10, 20, 30, 40, 50
PRAYER, CHAIN = 596, 1064


class GroupHealingTests(unittest.TestCase):
    def setUp(self):
        self.play = play = Mock(known_spells={PRAYER, CHAIN}, spellbook_seen=True, pending_worldport=None)
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.combat.blocking_cooldown.return_value = None
        play.combat.auras = {}
        play.objs = {
            guid: Mock(guid=guid, kind="player", combat_reach=1.5, entry=0, health=hp, max_health=100,
                       position=Mock(return_value=(x, 0, 0)), alive=Mock(return_value=True))
            for guid, x, hp in ((CASTER, 0, 100), (ANCHOR, 8, 70), (SAME_GROUP, 12, 90),
                                (OTHER_GROUP, 25, 60), (OUTSIDER, 10, 50))
        }
        play.me.return_value = play.objs[CASTER]
        group = {"members": [{"guid": str(guid), "name": str(guid), "subgroup_number": subgroup, "online": True}
                             for guid, subgroup in ((CASTER, 1), (ANCHOR, 1), (SAME_GROUP, 1), (OTHER_GROUP, 2))]}
        self.log = SimpleNamespace(events=[], sequence=1)
        self.world = SimpleNamespace(play=play, map_id=0, char_guid=CASTER, char_name="Healer", pos=(0, 0, 0),
                                     _mguid=lambda: CASTER, resolve_target={"Tank": ANCHOR, "Guest": OUTSIDER}.get,
                                     party=SimpleNamespace(group=group), client_catalog=None, casts=Mock(),
                                     combat_log=self.log)
        self.world.casts.run.return_value = {"status": "executed", "spell_id": PRAYER,
                                             "hits": [str(ANCHOR), str(SAME_GROUP)]}
        override = patch.object(healing, "spell_override", return_value=None)
        override.start()
        self.addCleanup(override.stop)

    def heal(self, spell=PRAYER, token="Tank", preview=False):
        return healing._run(self.world, spell, token, preview, 4)

    def log_heal(self, seq, target, source=CASTER, method="spell", effective=30, overheal=0):
        self.log.events.append({"sequence": seq, "type": "heal", "method": method, "spell_id": PRAYER,
                                "source_guid": str(source), "target_guid": str(target),
                                "effective_amount": effective, "overheal": overheal, "absorbed": 0})

    def test_prayer_preview_stays_in_anchor_subgroup(self):
        result = self.heal(preview=True)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["targeting"], "subgroup")
        self.assertEqual({row["guid"] for row in result["candidates"]},
                         {str(CASTER), str(ANCHOR), str(SAME_GROUP)})
        self.assertEqual(result["candidates"][0]["missing_health"], 30)
        self.world.casts.run.assert_not_called()

    def test_chain_preview_checks_first_bounce_distance_and_requires_group_anchor(self):
        result = self.heal(spell=CHAIN, preview=True)
        self.assertEqual(result["targeting"], "chain")
        self.assertNotIn(str(OTHER_GROUP), {row["guid"] for row in result["candidates"]})
        self.play.objs[OTHER_GROUP].position.return_value = (15, 0, 0)
        self.assertIn(str(OTHER_GROUP), {row["guid"] for row in self.heal(spell=CHAIN, preview=True)["candidates"]})
        self.assertEqual(self.heal(token="Guest")["status"], "outside_group")
        self.world.casts.run.assert_not_called()

    def test_collects_later_packets_from_this_cast_and_excludes_old_and_foreign_heals(self):
        self.log_heal(1, ANCHOR)

        def wait(ready, seconds, step):
            self.log_heal(2, ANCHOR, source=OTHER_GROUP)
            self.log_heal(3, SAME_GROUP, method="periodic")
            self.assertFalse(ready())
            self.log_heal(4, ANCHOR, effective=30, overheal=40)
            self.assertFalse(ready())
            self.log_heal(5, SAME_GROUP, effective=10, overheal=20)
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        result = self.heal()
        self.assertEqual(result["status"], "healed")
        self.assertEqual([row["sequence"] for row in result["heals"]], [4, 5])
        self.assertEqual((result["effective_amount"], result["overheal"]), (40, 60))
        self.assertEqual(result["unconfirmed_guids"], [])

    def test_prayer_confirms_each_recipient_using_only_the_casters_aura(self):
        stamp = time.monotonic() - 1
        self.play.combat.auras[CASTER] = {
            1: (stamp, {"spell_id": spirit_shell.ACTIVATION, "caster_guid": str(CASTER), "remaining_ms": 15000}),
        }
        shield = {"spell_id": spirit_shell.SHIELD, "caster_guid": str(CASTER), "remaining_ms": 15000,
                  "effect_mask": 1, "effect_amounts": [800.0], "stacks_or_charges": 0}

        def wait(ready, seconds, step):
            now = time.monotonic()
            self.play.combat.auras[ANCHOR] = {2: (now, shield)}
            self.play.combat.auras[SAME_GROUP] = {2: (now, dict(shield, caster_guid=str(OTHER_GROUP)))}
            self.assertFalse(ready())
            self.play.combat.auras[SAME_GROUP][3] = (now, dict(shield, effect_amounts=[500.0]))
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        result = self.heal()
        self.assertEqual(result["status"], "shielded")
        self.assertEqual([(row["target_guid"], row["remaining_absorb"]) for row in result["shields"]],
                         [(str(ANCHOR), 800), (str(SAME_GROUP), 500)])

    def test_hit_without_healing_remains_unconfirmed(self):
        def wait(ready, seconds, step):
            self.log_heal(2, ANCHOR)
            self.assertFalse(ready())

        self.play._wait.side_effect = wait
        result = self.heal()
        self.assertEqual(result["status"], "partially_confirmed")
        self.assertEqual(result["unconfirmed_guids"], [str(SAME_GROUP)])
