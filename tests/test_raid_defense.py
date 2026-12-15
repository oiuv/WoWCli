import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import raid_defense


class RaidDefenseTests(unittest.TestCase):
    def setUp(self):
        play = Mock(known_spells=set(raid_defense.SPELLS), spellbook_seen=True,
                    pending_worldport=None, talent_layout=None)
        self.play = play
        self.slots = {}
        play.combat.auras = self.slots
        play.combat.snapshot.side_effect = lambda guid: {
            "aura_baseline_received": True,
            "auras": [dict(row, slot=slot) for slot, (_, row) in self.slots.get(guid, {}).items()],
        }
        play.combat.blocking_cooldown.return_value = None
        play.is_dead.return_value = play.on_taxi.return_value = False
        play.objs = {guid: Mock(kind="player", max_health=100, combat_reach=1.5,
                                position=Mock(return_value=(x, 0, 0)), alive=Mock(return_value=True))
                     for guid, x in ((10, 0), (20, 8), (30, 50))}
        play.me.return_value = play.objs[10]
        members = [{"guid": str(guid), "name": f"Player {guid}", "online": True} for guid in (20, 30)]
        self.world = SimpleNamespace(play=play, party=SimpleNamespace(group={"members": members}),
                                     char_guid=10, char_name="Caster", map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: 10, casts=Mock(), client_catalog=None)
        self.world.casts.run.return_value = {"status": "executed", "hits": ["10", "20"]}

    def aura(self, guid, spell, *, stamp=1, caster=10, amounts=()):
        self.slots.setdefault(guid, {})[spell] = (stamp, {
            "spell_id": spell, "caster_guid": str(caster), "remaining_ms": 5000, "effect_amounts": list(amounts),
        })

    def test_glyph_preview_only_covers_paladin(self):
        self.aura(10, raid_defense.DEVOTION_GLYPH)
        result = raid_defense._run(self.world, 31821, True, 5)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["selected_spell"]["scope"], "self")
        self.assertEqual([row["eligibility"] for row in result["members"]], ["self_only", "self_only", "eligible"])
        self.world.casts.run.assert_not_called()

    def test_rallying_cry_waits_for_health_and_reports_the_increase(self):
        def wait(complete, _timeout, step):
            for guid in (10, 20):
                self.aura(guid, 97463, amounts=(20,))
            self.assertFalse(complete())
            for guid in (10, 20):
                self.play.objs[guid].max_health += 20
            self.assertTrue(complete())

        self.play._wait.side_effect = wait
        result = raid_defense._run(self.world, 97462, False, 5)
        self.assertEqual(result["status"], "applied")
        self.assertEqual(result["unconfirmed_guids"], [])
        self.assertEqual([(row["bonus_health"], row["max_health_increase"]) for row in result["recipients"]],
                         [(20, 20), (20, 20)])

    def test_devotion_requires_fresh_reduction_and_immunity_from_caster(self):
        self.aura(10, 31821)
        def wait(complete, _timeout, step):
            self.aura(20, 31821, amounts=(-20,))
            self.aura(20, 64364, caster=30)
            self.assertFalse(complete())
            self.aura(20, 64364)
            self.assertFalse(complete())

        self.play._wait.side_effect = wait
        result = raid_defense._run(self.world, 31821, False, 5)
        self.assertEqual(result["status"], "partially_confirmed")
        self.assertEqual(result["unconfirmed_guids"], ["10"])
        self.assertEqual([(row["guid"], row["observed_magic_reduction_pct"]) for row in result["recipients"]],
                         [("20", 20)])
