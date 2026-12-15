import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import holy_prism


FACTION = 3


def unit(guid, kind, faction, x):
    return SimpleNamespace(guid=guid, kind=kind, entry=95 if kind == "unit" else 0,
                           u32=lambda field: faction if field == FACTION else 0,
                           health=60, max_health=100, combat_reach=1.5, position=lambda: (x, 0, 0),
                           alive=lambda: True, attackable=lambda: True)


class HolyPrismTests(unittest.TestCase):
    def setUp(self):
        me = unit(7, "player", 1, 0)
        self.play = Mock(objs={7: me, 8: unit(8, "player", 1, 2), 10: unit(10, "unit", 17, 8)},
                         known_spells={114165}, pending_worldport=None)
        self.play.me.return_value = me
        self.play.is_dead.return_value = self.play.on_taxi.return_value = False
        self.play.combat.blocking_cooldown.return_value = None
        self.play._wait.side_effect = lambda check, wait, step: check()
        self.log = SimpleNamespace(events=[], sequence=10)
        self.world = SimpleNamespace(play=self.play, char_guid=7, char_name="Prism", map_id=0,
                                     pos=(0, 0, 0), _mguid=lambda: 7, resolve_target=int, casts=Mock(),
                                     client_catalog=None, party=SimpleNamespace(group=None), combat_log=self.log)

    def test_ally_preview_excludes_another_known_ally_from_damage_splash(self):
        result = holy_prism._run(self.world, "self", True, 5, FACTION)
        self.assertEqual(result["target_relation"], "ally")
        self.assertEqual([row["guid"] for row in result["candidates"]], ["10"])
        self.world.casts.run.assert_not_called()

    def test_enemy_cast_uses_native_child_effects_and_ignores_stale_logs(self):
        damage = {"sequence": 11, "source_guid": "7", "target_guid": "10", "spell_id": 114852,
                  "type": "damage", "effective_amount": 20}
        heal = {"sequence": 12, "source_guid": "7", "target_guid": "8", "spell_id": 114852,
                "type": "heal", "effective_amount": 13, "overheal": 2, "absorbed": 0}
        self.log.events.append(dict(heal, sequence=10))

        def cast(*args, **kwargs):
            self.log.events.extend([damage, heal, dict(heal, sequence=13, source_guid="11")])
            self.log.sequence = 13
            return {"status": "executed", "combat_log_sequence": 13}

        self.world.casts.run.side_effect = cast
        result = holy_prism._run(self.world, "10", False, 5, FACTION)
        self.assertEqual(result["status"], "observed")
        self.assertEqual(result["mode"], "enemy")
        self.assertEqual(result["primary"], damage)
        self.assertEqual(result["splash"], [heal])
        self.assertEqual(result["healing"]["effective_amount"], 13)
        self.assertEqual(result["effective_damage"], 20)
