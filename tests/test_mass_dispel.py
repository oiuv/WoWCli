import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import dispels, mass_dispel


CASTER, ALLY, ENEMY, OUTSIDE = 1, 2, 3, 4
FIELD = 14
CENTER = (10, 0, 0)


class MassDispelTests(unittest.TestCase):
    def setUp(self):
        play = self.play = Mock(spellbook_seen=True, known_spells={mass_dispel.SPELL}, pending_worldport=None)
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.combat.blocking_cooldown.return_value = None
        play.objs = {
            guid: Mock(guid=guid, kind="unit" if guid in (ENEMY, OUTSIDE) else "player", entry=guid,
                       alive=Mock(return_value=True), combat_reach=1.5, u64=Mock(return_value=ALLY),
                       attackable=Mock(return_value=True), position=Mock(return_value=(x, 0, 0)))
            for guid, x in ((CASTER, 0), (ALLY, 10), (ENEMY, 23), (OUTSIDE, 29))
        }
        play.me.return_value = play.objs[CASTER]
        self.rows = {}
        play.combat.snapshot.side_effect = lambda guid: {"auras": self.rows.get(guid, []), "aura_baseline_received": True}
        catalog = Mock()
        catalog.lookup.side_effect = lambda kind, spell: {"name": str(spell)}
        catalog.spell_dispel_type.side_effect = {122: 1, 20217: 1, 118253: 4}.get
        self.world = SimpleNamespace(
            play=play, char_guid=CASTER, char_name="Priest", map_id=0, pos=(0, 0, 0), client_catalog=catalog,
            _mguid=lambda: CASTER, resolve_target={"Ally": ALLY}.get,
            party=SimpleNamespace(group={"members": [{"guid": str(ALLY), "name": "Ally"}]}),
            casts=Mock(), dispels=dispels.Dispels())
        self.world.casts.run.return_value = {"status": "executed"}

    def aura(self, guid, spell, harmful):
        self.rows.setdefault(guid, []).append({"spell_id": spell, "flags": 16 if harmful else 2,
                                               "caster_guid": str(ENEMY), "remaining_ms": 7000})

    def test_preview_resolves_anchor_and_excludes_outside_radius_and_nonmagic(self):
        self.aura(ALLY, 122, harmful=True)
        self.aura(ALLY, 118253, harmful=True)
        self.aura(ENEMY, 20217, harmful=False)
        self.aura(OUTSIDE, 20217, harmful=False)
        result = mass_dispel._run(self.world, "Ally", None, True, 3, FIELD)
        self.assertEqual(result["center"], CENTER)
        by_guid = {row["guid"]: row for row in result["units"]}
        self.assertNotIn(str(OUTSIDE), by_guid)
        self.assertEqual([row["spell_id"] for row in by_guid[str(ALLY)]["magic_auras"]], [122])
        self.assertEqual(by_guid[str(ENEMY)]["observed_relation"], "attacking_party")
        self.world.casts.run.assert_not_called()

    def test_cast_collects_friendly_and_triggered_hostile_logs_from_this_caster(self):
        observer = self.world.dispels

        def log(spell, target, status="dispelled", caster=CASTER):
            observer.observe({"caster_guid": str(caster), "target_guid": str(target), "spell_id": spell,
                              "status": status, "aura_ids": [122 if target == ALLY else 20217]})

        def cast(*args, **options):
            log(32375, ALLY)
            log(32592, ENEMY, caster=OUTSIDE)
            return {"status": "executed"}

        self.world.casts.run.side_effect = cast
        self.play._wait.side_effect = lambda *args, **options: log(32592, ENEMY, status="failed")
        result = mass_dispel._run(self.world, None, CENTER, False, 4, FIELD)
        self.assertEqual(result["status"], "partially_dispelled")
        self.assertEqual([(row["spell_id"], row["target_guid"]) for row in result["logs"]],
                         [(32375, str(ALLY)), (32592, str(ENEMY))])
        self.assertIsNone(observer.pending)
        self.world.casts.run.assert_called_once_with(self.world, 32375, None, 4, destination=CENTER,
                                                     check_cooldown=True)

    def test_out_of_range_does_not_cast(self):
        result = mass_dispel._run(self.world, None, (40, 0, 0), False, 4, FIELD)
        self.assertEqual(result["status"], "out_of_range")
        self.assertFalse(result["request_sent"])
        self.world.casts.run.assert_not_called()
