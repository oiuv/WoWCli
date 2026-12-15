import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import raid_buffs


def player(guid, x):
    return SimpleNamespace(guid=guid, kind="player", max_health=100, combat_reach=1,
                           position=lambda: (x, 0, 0), alive=lambda: True)


def aura(spell, source, slot):
    return {"spell_id": spell, "slot": slot, "caster_guid": str(source), "remaining_ms": 300000}


class RaidBuffTests(unittest.TestCase):
    def setUp(self):
        self.auras = {7: {}, 8: {}}
        combat = Mock(auras=self.auras)
        combat.snapshot.side_effect = lambda guid: {
            "auras": [row for _, row in self.auras.get(guid, {}).values()],
            "aura_baseline_received": guid == 7,
        }
        combat.blocking_cooldown.return_value = None
        play = Mock(objs={7: player(7, 0), 8: player(8, 5)}, known_spells={20217, 19740, 115921},
                    spellbook_seen=True, pending_worldport=None, combat=combat)
        play.is_dead.return_value = play.on_taxi.return_value = False
        play._wait.side_effect = lambda check, _timeout, step: check()
        roster = [{"guid": "7", "name": "Caster", "online": True},
                  {"guid": "8", "name": "Other", "online": True},
                  {"guid": "9", "name": "Away", "online": False}]
        self.world = SimpleNamespace(play=play, char_guid=7, char_name="Caster", map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: 7, party=SimpleNamespace(group={"members": roster}),
                                     casts=Mock(), client_catalog=SimpleNamespace(learned_replacements={}))

    def test_preview_covers_equivalent_categories_and_identifies_casters_other_blessing(self):
        self.auras[7][1] = (1, aura(1126, 8, 1))
        self.auras[7][2] = (1, aura(19740, 7, 2))
        data = raid_buffs._run(self.world, 20217, True, 2)
        me, other, away = data["members"]
        self.assertEqual(me["missing"], [])
        self.assertEqual(me["other_blessing_from_caster"]["spell_id"], 19740)
        self.assertIsNone(other["missing"])
        self.assertEqual(away["eligibility"], "offline")
        self.assertFalse(data["request_sent"])
        self.world.casts.run.assert_not_called()

    def test_only_a_fresh_aura_from_this_caster_confirms_wrapped_spell(self):
        self.auras[7][1] = (1, aura(117666, 7, 1))

        def cast(*args, **kwargs):
            self.auras[8][1] = (2, aura(117666, 42, 1))
            return {"status": "executed", "hits": ["7"]}

        self.world.casts.run.side_effect = cast
        data = raid_buffs._run(self.world, 115921, False, 2)
        self.world.casts.run.assert_called_once_with(self.world, 115921, 7, 2, check_cooldown=True)
        self.assertEqual(data["status"], "already_covered")
        self.assertEqual(data["recipients"], [])
        self.assertEqual(data["still_covered_guids"], ["7", "8"])

        def refresh(*args, **kwargs):
            self.auras[7][1] = (3, aura(117666, 7, 1))
            self.auras[8][1] = (3, aura(117666, 7, 1))
            return {"status": "executed", "hits": ["7"]}

        self.world.casts.run.side_effect = refresh
        result = raid_buffs._run(self.world, 115921, False, 2)
        self.assertEqual(result["status"], "applied")
        self.assertEqual([row["guid"] for row in result["recipients"]], ["7", "8"])
        self.assertTrue(all(row["aura"]["spell_id"] == 117666 for row in result["recipients"]))
