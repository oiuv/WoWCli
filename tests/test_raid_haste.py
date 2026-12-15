import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import raid_haste


CASTER, ALLY, GUEST = 10, 22, 23
HEROISM, EXHAUSTION = 32182, 57723


class RaidHasteTests(unittest.TestCase):
    def setUp(self):
        self.play = Mock(known_spells={HEROISM}, spellbook_seen=True, pending_worldport=None)
        self.play.is_dead.return_value = False
        self.play.on_taxi.return_value = False
        self.play.combat.blocking_cooldown.return_value = None
        self.play.combat.auras = {}
        self.play.combat.snapshot.side_effect = lambda guid: {
            "aura_baseline_received": True,
            "auras": [dict(data, slot=slot) for slot, (_, data) in self.play.combat.auras.get(guid, {}).items()],
        }
        self.play.objs = {guid: Mock(kind="player", max_health=700, combat_reach=1.5, alive=Mock(return_value=True),
                                    position=Mock(return_value=(8, 0, 0))) for guid in (CASTER, ALLY, GUEST)}
        self.play.me.return_value = self.play.objs[CASTER]
        group = {"members": [{"guid": str(ALLY), "name": "Ally", "online": True}]}
        self.world = SimpleNamespace(play=self.play, char_guid=CASTER, char_name="Caster", map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: CASTER, party=SimpleNamespace(group=group),
                                     client_catalog=None, casts=Mock())
        self.world.casts.run.return_value = {"status": "executed", "hits": [str(ALLY), str(GUEST)]}

    def aura(self, guid, spell, at=1, source=CASTER):
        self.play.combat.auras.setdefault(guid, {})[spell] = (
            at, {"caster_guid": str(source), "spell_id": spell, "remaining_ms": 9000})

    def run_cast(self):
        return raid_haste._run(self.world, True, False, 2)

    def test_reports_lockouts_from_other_haste_spells_when_previewing(self):
        self.aura(ALLY, 80354, source=ALLY)
        result = raid_haste._run(self.world, True, True, 2)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["spell"]["spell_id"], HEROISM)
        self.assertEqual([(row["name"], row["eligibility"]) for row in result["members"]],
                         [("Ally", "exhausted"), ("Caster", "eligible")])
        self.world.casts.run.assert_not_called()

    def test_confirms_both_fresh_auras_on_member_only(self):
        def wait(ready, timeout, step):
            self.aura(ALLY, HEROISM)
            self.assertFalse(ready())
            self.aura(ALLY, EXHAUSTION, source=ALLY)
            self.aura(GUEST, HEROISM)
            self.aura(GUEST, EXHAUSTION, source=GUEST)
            self.assertTrue(ready())

        self.play._wait.side_effect = wait
        result = self.run_cast()
        self.assertEqual(result["status"], "applied")
        self.assertEqual([row["guid"] for row in result["recipients"]], [str(ALLY)])
        self.assertEqual(result["recipients"][0]["lockout"]["caster_guid"], str(ALLY))
        self.world.casts.run.assert_called_once_with(self.world, HEROISM, None, 2, check_cooldown=True)

    def test_ignores_old_haste_and_fresh_haste_from_another_caster(self):
        self.aura(ALLY, HEROISM)

        def wait(ready, timeout, step):
            self.aura(ALLY, EXHAUSTION, source=ALLY)
            self.assertFalse(ready())
            self.aura(ALLY, HEROISM, at=2, source=GUEST)
            self.assertFalse(ready())

        self.play._wait.side_effect = wait
        result = self.run_cast()
        self.assertEqual(result["status"], "auras_unconfirmed")
        self.assertEqual(result["unconfirmed_guids"], [str(ALLY)])

    def test_does_not_cast_when_everyone_is_exhausted(self):
        self.aura(ALLY, 95809)
        self.aura(CASTER, 57724)
        self.assertEqual(self.run_cast()["status"], "no_eligible_targets")
        self.world.casts.run.assert_not_called()

    def test_noncasters_can_inspect_effects_without_attempting_to_cast(self):
        self.play.known_spells.clear()
        self.aura(ALLY, 90355)
        result = raid_haste._run(self.world, False, False, 2)
        self.assertEqual(result["status"], "observed")
        self.assertIsNone(result["spell"])
        self.assertEqual(result["members"][0]["haste"][0]["name"], "Ancient Hysteria")
        self.assertEqual(self.run_cast()["status"], "spell_not_learned")
        self.world.casts.run.assert_not_called()
