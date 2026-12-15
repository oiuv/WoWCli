import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import concealment


CASTER, NEAR, FAR, PET = 10, 11, 12, 21
COMBAT_FLAG = 0x80000


def unit(pos, kind="player", flags=0):
    return Mock(kind=kind, combat_reach=1.5, unit_flags=flags, max_health=100,
                alive=Mock(return_value=True), position=Mock(return_value=pos))


def effect(spell, caster=CASTER):
    return {"spell_id": spell, "caster_guid": str(caster), "remaining_ms": 3500}


class ConcealmentTests(unittest.TestCase):
    def setUp(self):
        self.play = Mock(known_spells={114018, 51753}, pending_worldport=None)
        own = unit((0, 0, 0))
        self.play.me.return_value = own
        self.play.is_dead.return_value = False
        self.play.on_taxi.return_value = False
        self.play.in_combat.return_value = False
        self.play.controlled_guid.return_value = PET
        self.play.combat.blocking_cooldown.return_value = None
        self.play.objs = {CASTER: own, NEAR: unit((5, 0, 0)), FAR: unit((25, 0, 0)),
                          PET: unit((2, 0, 0), "unit")}
        self.auras = {}
        self.play.combat.snapshot.side_effect = lambda guid: {"auras": self.auras.get(guid, [])}
        self.world = SimpleNamespace(play=self.play, char_guid=CASTER, char_name="Caster", map_id=0,
                                     pos=(0, 0, 0), _mguid=lambda: CASTER, client_catalog=Mock(), casts=Mock(),
                                     party=SimpleNamespace(group={"members": [
                                         {"guid": str(guid), "name": name, "online": True}
                                         for guid, name in ((CASTER, "Caster"), (NEAR, "Near"), (FAR, "Far"))]}))
        self.world.casts.run.return_value = {"status": "executed"}

    def test_camouflage_waits_for_visible_pet_and_reports_hidden_separately(self):
        def wait(ready, timeout, step):
            self.auras[CASTER] = [effect(51755)]
            self.assertFalse(ready())
            self.auras[PET] = [effect(51755, PET), effect(80325, PET)]
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        with patch.object(concealment.spell_requirements, "form_requirements", return_value={"status": "none"}):
            result = concealment._run(self.world, "camouflage", "cast", False, 2, COMBAT_FLAG)
        self.assertEqual(result["status"], "active")
        self.assertTrue(result["hunter"]["camouflaged"])
        self.assertFalse(result["hunter"]["hidden"])
        self.assertTrue(result["pet"]["hidden"])

    def test_shroud_checks_range_and_combat_in_preview_without_casting(self):
        self.play.objs[NEAR].unit_flags = COMBAT_FLAG
        with patch.object(concealment.spell_requirements, "form_requirements", return_value={"status": "met"}):
            result = concealment._run(self.world, "shroud", "cast", True, 2, COMBAT_FLAG)
        self.assertEqual(result["status"], "ready")
        eligibility = {row["guid"]: row["eligibility"] for row in result["members"]}
        self.assertEqual(eligibility, {"10": "candidate", "11": "in_combat", "12": "outside_radius"})
        self.world.casts.run.assert_not_called()

    def test_shroud_does_not_credit_another_casters_aura(self):
        def wait(ready, timeout, step):
            self.auras[CASTER] = [effect(114018)]
            self.auras[NEAR] = [effect(115834, 99)]
            self.assertFalse(ready())

        self.play._wait.side_effect = wait
        with patch.object(concealment.spell_requirements, "form_requirements", return_value={"status": "met"}):
            result = concealment._run(self.world, "shroud", "cast", False, 2, COMBAT_FLAG)
        self.assertEqual(result["status"], "partially_confirmed")
        self.assertEqual(result["covered_guids"], [])
        self.assertEqual(result["unconfirmed_guids"], ["11"])

    def test_shroud_verifies_its_caster_by_the_driver_aura(self):
        def wait(ready, timeout, step):
            self.auras[CASTER] = [effect(114018)]
            self.auras[NEAR] = [effect(115834)]
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        with patch.object(concealment.spell_requirements, "form_requirements", return_value={"status": "met"}):
            result = concealment._run(self.world, "shroud", "cast", False, 2, COMBAT_FLAG)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["covered_guids"], ["11"])
        self.assertEqual(result["shroud_aura"][0]["spell_id"], 114018)
