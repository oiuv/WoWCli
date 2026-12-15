import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import dynamic_objects, smoke_bomb


def player(guid, x):
    return SimpleNamespace(guid=guid, kind="player", health=100, max_health=100,
                           combat_reach=1.5, position=lambda: (x, 0, 0), alive=lambda: True)


def cloud(guid, owner, x):
    return SimpleNamespace(guid=guid, kind="dynobj", position=lambda: (x, 0, 0),
                           u64=lambda field: owner if field == dynamic_objects.CASTER else 0,
                           u32=lambda field: 76577 if field == dynamic_objects.SPELL else 0)


class SmokeBombTests(unittest.TestCase):
    def setUp(self):
        self.play = Mock(objs={7: player(7, 20), 8: player(8, 4)}, pending_worldport=None,
                         spellbook_seen=True, known_spells={76577})
        combat = self.play.combat
        combat.auras = {}
        combat.snapshot.side_effect = lambda guid: {"auras": [aura for _, aura in combat.auras.get(guid, {}).values()]}
        combat.blocking_cooldown.return_value = None
        self.play.me.return_value = self.play.objs[7]
        self.play.is_dead.return_value = self.play.on_taxi.return_value = False
        self.play._wait.side_effect = lambda condition, timeout, step: condition()
        group = {"members": [{"guid": "8", "name": "Ally", "online": True}]}
        self.world = SimpleNamespace(play=self.play, char_guid=7, char_name="Rogue", map_id=0,
                                     pos=(20, 0, 0), _mguid=lambda: 7, client_catalog=None,
                                     party=SimpleNamespace(group=group), casts=Mock())

    def aura(self, guid, slot, owner, mask, stamp=1):
        row = {"spell_id": 88611, "slot": slot, "caster_guid": str(owner),
               "effect_mask": mask, "remaining_ms": None}
        self.play.combat.auras.setdefault(guid, {})[slot] = (stamp, row)

    def test_state_only_counts_owned_reduction_and_uses_fixed_cloud_position(self):
        self.play.known_spells.clear()
        self.play.objs.update({40: cloud(40, 7, 0), 41: cloud(41, 9, 0)})
        self.aura(7, 1, 7, 1)
        self.aura(7, 2, 8, 2)
        self.aura(8, 1, 7, 3)

        found, = smoke_bomb._run(self.world, "state", False, 4)["clouds"]

        self.assertEqual(found["position"], (0, 0, 0))
        self.assertEqual([row["guid"] for row in found["protected"]], ["8"])
        self.world.casts.run.assert_not_called()

    def test_cast_requires_a_new_owned_cloud_and_fresh_protection(self):
        self.play.objs[40] = cloud(40, 7, 20)
        self.aura(8, 1, 7, 3)

        def cast(*args, **kwargs):
            self.play.objs.update({41: cloud(41, 8, 0), 42: cloud(42, 7, 0)})
            self.aura(7, 1, 7, 1)
            return {"status": "executed"}

        self.world.casts.run.side_effect = cast
        result = smoke_bomb._run(self.world, "cast", False, 4)
        self.assertEqual(result["cloud"]["guid"], "42")
        self.assertEqual(result["status"], "placed")
        self.assertEqual(result["protected"], [])
        self.assertEqual(result["unconfirmed_guids"], ["8"])
