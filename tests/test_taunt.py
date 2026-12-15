import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import taunt


CASTER, CREATURE, OTHER = 1, 2, 3
FIELD = 14


class TauntTests(unittest.TestCase):
    def setUp(self):
        self.me = Mock(combat_reach=1.5, shapeshift_form=0, u64=Mock(return_value=CREATURE))
        self.unit = Mock(kind="unit", entry=94, combat_reach=1.5, u64=Mock(return_value=OTHER),
                         alive=Mock(return_value=True), attackable=Mock(return_value=True),
                         position=Mock(return_value=(8, 0, 0)))
        self.play = Mock(known_spells={355}, spellbook_seen=True, pending_worldport=None, objs={CREATURE: self.unit})
        self.play.me.return_value = self.me
        self.play.is_dead.return_value = False
        self.play.on_taxi.return_value = False
        self.play.combat.blocking_cooldown.return_value = None
        self.world = SimpleNamespace(play=self.play, char_guid=CASTER, map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: CASTER, client_catalog=None, casts=Mock())
        self.world.casts.run.return_value = {"status": "executed", "hits": [str(CREATURE)]}

    def run_taunt(self, preview=False):
        return taunt._run(self.world, None, preview, 2, FIELD)

    def test_waits_for_victim_change_after_the_cast_hits(self):
        def wait(ready, timeout, step):
            self.assertFalse(ready())
            self.unit.u64.return_value = CASTER
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        result = self.run_taunt()
        self.assertEqual(result["status"], "switched")
        self.assertEqual(result["previous_victim_guid"], str(OTHER))
        self.assertEqual(result["current_victim_guid"], str(CASTER))
        self.world.casts.run.assert_called_once_with(self.world, 355, CREATURE, 2, check_cooldown=True)

    def test_cast_hit_alone_does_not_confirm_taunt(self):
        result = self.run_taunt()
        self.assertEqual(result["status"], "victim_unconfirmed")
        self.assertEqual(result["current_victim_guid"], str(OTHER))

    def test_rejects_a_spell_miss_even_if_victim_has_changed(self):
        def miss(*args, **kwargs):
            self.unit.u64.return_value = CASTER
            return {"status": "executed", "hits": [], "misses": [{"guid": str(CREATURE)}]}

        self.world.casts.run.side_effect = miss
        self.assertEqual(self.run_taunt()["status"], "target_not_hit")
        self.play._wait.assert_not_called()

    def test_skips_creature_already_targeting_caster(self):
        self.unit.u64.return_value = CASTER
        self.assertEqual(self.run_taunt()["status"], "already_targeting_you")
        self.world.casts.run.assert_not_called()

    def test_growl_requires_bear_form(self):
        self.play.known_spells = {6795}
        self.assertEqual(self.run_taunt()["status"], "form_required")
        self.world.casts.run.assert_not_called()

    def test_provoke_preview_uses_its_longer_range(self):
        self.unit.position.return_value = (37, 0, 0)
        self.assertEqual(self.run_taunt()["status"], "out_of_range")
        self.play.known_spells = {115546}
        with patch.object(taunt.spell_requirements, "form_requirements", return_value={"status": "none"}):
            result = self.run_taunt(preview=True)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["spell_name"], "Provoke")
        self.world.casts.run.assert_not_called()
