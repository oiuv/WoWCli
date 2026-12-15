import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import intervene


CASTER, ALLY, GUEST = 10, 22, 23
ORIGIN, DESTINATION = (0, 0, 0), (15, 0, 0)


class InterveneTests(unittest.TestCase):
    def setUp(self):
        play = Mock(known_spells={intervene.INTERVENE}, spellbook_seen=True,
                    pending_worldport=None, own_spline=None)
        self.me = Mock(combat_reach=1.5, spline=None)
        play.me.return_value = self.me
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.combat.blocking_cooldown.return_value = None
        play.combat.auras = {}
        play.combat.snapshot.side_effect = lambda guid: {
            "auras": [dict(data, slot=slot) for slot, (_, data) in play.combat.auras.get(guid, {}).items()]
        }
        self.ally = Mock(guid=ALLY, kind="player", entry=0, combat_reach=1.5,
                         position=Mock(return_value=DESTINATION), alive=Mock(return_value=True))
        play.objs = {ALLY: self.ally, GUEST: Mock(kind="player", position=Mock(return_value=(8, 0, 0)))}
        self.world = SimpleNamespace(play=play, char_guid=CASTER, map_id=0, pos=ORIGIN,
                                     _mguid=lambda: CASTER, resolve_target={"Ally": ALLY, "Guest": GUEST}.get,
                                     party=SimpleNamespace(group={"members": [{"guid": str(ALLY), "name": "Ally"}]}),
                                     client_catalog=SimpleNamespace(learned_replacements={}), casts=Mock())
        self.world.casts.run.return_value = {"status": "executed", "hits": [str(ALLY)]}

    def aura(self, spell, at, caster=CASTER):
        slots = self.world.play.combat.auras.setdefault(ALLY, {})
        slots[spell] = (at, {"caster_guid": str(caster), "spell_id": spell, "remaining_ms": 9600})

    def land(self):
        self.me.spline = Mock(dur=350, pts=[ORIGIN, DESTINATION], end_t=Mock(return_value=98))
        self.world.pos = DESTINATION

    def test_preview_validates_access_and_does_not_cast(self):
        self.assertEqual(intervene._run(self.world, "Guest", True, 2)["status"], "outside_group")
        self.assertEqual(intervene._run(self.world, "Ally", True, 2)["status"], "ready")
        self.world.casts.run.assert_not_called()

    def test_fresh_own_protection_can_be_consumed_during_the_charge(self):
        def wait(ready, timeout, step):
            self.assertFalse(ready())
            self.aura(intervene.INTERVENE_AURA, 1)
            self.assertFalse(ready())
            self.world.play.combat.auras.clear()
            self.land()
            self.assertTrue(ready())

        self.world.play._wait.side_effect = wait
        with patch.object(intervene.time, "time", return_value=100):
            result = intervene._run(self.world, "Ally", False, 2)
        self.assertEqual(result["status"], "protected")
        self.assertFalse(result["protection"][0]["active"])
        self.assertEqual(result["charge"]["destination"], DESTINATION)

    def test_another_warriors_aura_cannot_confirm_protection(self):
        def wait(ready, timeout, step):
            self.aura(intervene.INTERVENE_AURA, 1, caster=99)
            self.land()

        self.world.play._wait.side_effect = wait
        with patch.object(intervene.time, "time", return_value=100):
            result = intervene._run(self.world, "Ally", False, 2)
        self.assertEqual(result["status"], "protection_unconfirmed")
        self.assertEqual(result["protection"], [])

    def test_safeguard_requires_both_observed_protection_effects(self):
        self.world.play.known_spells.add(intervene.SAFEGUARD)
        self.world.client_catalog.learned_replacements = {intervene.INTERVENE: [(intervene.SAFEGUARD, "talent")]}
        self.world.client_catalog.has_spell = lambda spell: spell == intervene.SAFEGUARD

        def wait(ready, timeout, step):
            self.land()
            self.aura(intervene.SAFEGUARD, 1)
            self.assertFalse(ready())
            self.aura(intervene.SAFEGUARD_REDUCTION, 2)
            self.assertTrue(ready())

        self.world.play._wait.side_effect = wait
        with patch.object(intervene.time, "time", return_value=100):
            result = intervene._run(self.world, "Ally", False, 2)
        self.assertEqual(result["status"], "protected")
        self.assertEqual(result["spell_id"], intervene.SAFEGUARD)
        self.assertEqual({a["spell_id"] for a in result["protection"]}, {intervene.SAFEGUARD, intervene.SAFEGUARD_REDUCTION})
        self.world.casts.run.assert_called_once_with(self.world, intervene.INTERVENE, ALLY, 2, check_cooldown=True)
