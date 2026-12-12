import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import shekzeer


class ShekzeerTests(unittest.TestCase):
    def setUp(self):
        self.auras = {}
        self.objects = {}
        self.ally = self.add(2, 0, (1, 0, 0), kind="player")
        self.bubble = self.add(3, shekzeer.BUBBLE, (1, 0, 0))
        self.play = SimpleNamespace(objs=self.objects, combat=SimpleNamespace(auras=self.auras),
                                    objects_of=lambda entry, kinds: [obj for obj in self.objects.values()
                                                                      if obj.entry == entry and obj.kind in kinds],
                                    pending_worldport=None, is_dead=lambda: False, vehicle=False,
                                    flight=SimpleNamespace(airborne=False), on_taxi=lambda: False,
                                    walk_to=Mock(), _wait=Mock())
        self.world = SimpleNamespace(play=self.play, char_guid=1, char_name="Neryth", map_id=shekzeer.MAP_ID,
                                     pos=(0, 0, 0), on_transport=False,
                                     party=SimpleNamespace(group={"members": [{"guid": "2", "name": "Harvane"}]}))

    def add(self, guid, entry, position, *, kind="unit", target=0):
        obj = SimpleNamespace(guid=guid, entry=entry, kind=kind, position=lambda: position,
                              alive=lambda: True, u64=lambda _: target, combat_reach=2.0)
        self.objects[guid] = obj
        return obj

    def aura(self, guid, spell, stacks=1):
        self.auras.setdefault(guid, {})[spell] = (0, {"spell_id": spell, "stacks_or_charges": stacks})

    def test_pickup_requires_resin_aura_and_selected_pool_disappearance(self):
        self.add(4, shekzeer.POOL, (0, 0, 0))

        def updates(confirmed, *_args, **_kwargs):
            self.aura(1, shekzeer.STICKY)
            self.assertFalse(confirmed())
            del self.objects[4]
            self.assertTrue(confirmed())

        self.play._wait.side_effect = updates
        result = shekzeer._pickup(self.world, 4, lambda: 10)
        self.assertEqual((result["status"], result["pool_guid"]), ("resin_picked_up", "4"))

    def test_merge_requires_both_auras_to_clear_and_a_new_bubble(self):
        for guid in (1, 2):
            self.aura(guid, shekzeer.STICKY)

        def updates(confirmed, *_args, **_kwargs):
            self.auras[1].clear()
            self.add(4, shekzeer.BUBBLE, (1, 0, 0))
            self.assertFalse(confirmed())
            self.auras[2].clear()
            self.assertTrue(confirmed())

        self.play._wait.side_effect = updates
        result = shekzeer._merge(self.world, "harvane", lambda: 10)
        self.assertEqual((result["status"], result["resin_guid"]), ("resin_merged", "4"))

    def test_deposit_confirms_existing_bubble_becoming_an_armed_trap(self):
        self.aura(1, shekzeer.STICKY)
        self.aura(3, shekzeer.GROWING, 4)

        def updates(confirmed, *_args, **_kwargs):
            self.auras[1].clear()
            self.assertFalse(confirmed())
            self.auras[3].clear()
            self.aura(3, shekzeer.ARMED)
            self.assertTrue(confirmed())

        self.play._wait.side_effect = updates
        result = shekzeer._deposit(self.world, 3, lambda: 10)
        self.assertEqual((result["status"], result["trap_guid"]), ("trap_armed", "3"))

    def test_lure_only_moves_when_selected_guard_is_pursuing_character(self):
        self.add(4, 63591, (5, 0, 0), target=self.ally.guid)
        self.aura(3, shekzeer.ARMED)
        result = shekzeer._lure(self.world, 4, 3, 22, lambda: 10)
        self.assertEqual(result["status"], "guard_not_targeting_character")
        self.play.walk_to.assert_not_called()

    def test_lure_accepts_trapped_aura_after_target_clears_within_combat_reach(self):
        guard = self.add(4, 63591, (6.7, 0, 0), target=self.world.char_guid)
        self.aura(3, shekzeer.ARMED)

        def movement(*_args, abort_fn, **_kwargs):
            guard.u64 = lambda _: 0
            self.assertTrue(abort_fn())
            return "abort"

        def updates(confirmed, *_args, **_kwargs):
            self.assertFalse(confirmed())
            self.aura(4, shekzeer.TRAPPED)
            self.assertTrue(confirmed())

        self.play.walk_to.side_effect = movement
        self.play._wait.side_effect = updates
        result = shekzeer._lure(self.world, 4, 3, 22, lambda: 10)
        self.assertEqual(result["status"], "guard_trapped")
        self.assertEqual(result["movement"], "stopped_at_trap")
