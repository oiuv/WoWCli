import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import combat_log, havoc


class HavocTests(unittest.TestCase):
    def setUp(self):
        self.caster, self.primary, self.secondary = 10, 20, 30
        units = {guid: Mock(kind="unit", guid=guid, entry=94)
                 for guid in (self.caster, self.primary, self.secondary)}
        play = self.play = Mock(objs=units, known_spells={havoc.SPELL, havoc.CHAOS_BOLT, 17962},
                                pending_worldport=None, talent_layout=None, spellbook_seen=True)
        play.me.return_value = units[self.caster]
        play.is_dead.return_value = play.on_taxi.return_value = False
        play.cast_control.active = None
        play.combat.blocking_cooldown.return_value = None
        play.combat.auras = {}
        self.rows = play.combat.auras
        self.log = combat_log.CombatLog()
        self.log.sequence = 3
        self.world = SimpleNamespace(play=play, char_guid=self.caster, map_id=0, _mguid=lambda: self.caster,
                                     client_catalog=None, casts=Mock(), combat_log=self.log)

    def aura(self, guid, caster, charges):
        entry = {"spell_id": havoc.SPELL, "caster_guid": str(caster), "remaining_ms": 15000,
                 "stacks_or_charges": charges}
        self.rows.setdefault(guid, {})[0] = (time.monotonic(), entry)

    def test_chaos_bolt_preview_reads_charges_from_the_warlock(self):
        self.aura(self.caster, self.caster, 2)
        self.aura(self.secondary, self.caster, 1)
        with (patch.object(havoc.targeting, "resolve", return_value=self.primary),
              patch.object(havoc, "_target", return_value={"status": "in_range"})):
            result = havoc._run(self.world, "strike", havoc.CHAOS_BOLT, "primary", True, 1, None)
        self.assertEqual(result["status"], "insufficient_charges")
        self.assertEqual(result["expected_charge_cost"], 3)
        self.assertFalse(result["request_sent"])
        self.world.casts.run.assert_not_called()

    def test_copy_hit_is_independent_of_primary_miss_and_matching_damage(self):
        self.aura(self.caster, self.caster, 3)
        self.aura(self.secondary, 99, 1)
        self.assertEqual(havoc.state(self.world)["marked_targets"], [])
        self.aura(self.secondary, self.caster, 1)
        secondary = str(self.secondary)
        self.world.casts.run.return_value = {
            "status": "executed", "hits": [secondary], "misses": [{"guid": str(self.primary), "reason": 1}]}
        damage = {"type": "damage", "method": "spell", "spell_id": 17962,
                  "source_guid": str(self.caster), "target_guid": secondary, "sequence": 3, "amount": 100}
        self.log.events.append(damage)

        def wait(check, timeout, step):
            self.aura(self.caster, self.caster, 2)
            self.assertFalse(check())
            self.log.events.append(dict(damage, sequence=4))
            self.assertTrue(check())

        self.play._wait.side_effect = wait
        with (patch.object(havoc.targeting, "resolve", return_value=self.primary),
              patch.object(havoc, "_target", return_value={"status": "in_range"})):
            result = havoc._run(self.world, "strike", 17962, "primary", False, 1, None)
        self.assertEqual(result["status"], "copied")
        self.assertEqual(result["after"]["charges"], 2)
        self.assertEqual([row["sequence"] for row in result["damage"]], [4])
