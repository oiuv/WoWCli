import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import healthstone


OWNER_FIELD = 8
CHARGE_FIELD = 24
WELL_GUID = 40
CHARACTER = 10
OWNER = 20
STONE_GUID = 55


class HealthstoneTests(unittest.TestCase):
    def setUp(self):
        play = Mock(known_spells={healthstone.CREATE, healthstone.SOULWELL}, spellbook_seen=True,
                    pending_worldport=None, objs={})
        play.inventory.return_value = []
        play.combat.blocking_cooldown.return_value = None
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.objects_of.side_effect = lambda *_: list(play.objs.values())
        self.world = SimpleNamespace(play=play, char_guid=CHARACTER, map_id=0, pos=(1, 2, 3),
                                     party=SimpleNamespace(group=None), on_transport=False,
                                     client_catalog=Mock(), casts=Mock(), gameobject_use=Mock(),
                                     _mguid=lambda: CHARACTER)

    def command(self, *args):
        pos = [arg for arg in args if "=" not in arg]
        opts = dict(arg.split("=", 1) for arg in args if "=" in arg)
        with patch.object(healthstone, "emit_data") as emit:
            healthstone.execute(self.world, args, pos, opts, OWNER_FIELD, CHARGE_FIELD)
        self.assertEqual(emit.call_args.args[1], "healthstone_result")
        return emit.call_args.args[2]

    def stone(self, charges):
        obj = Mock()
        obj.u32.side_effect = lambda field: (1 << 32) - charges if field == CHARGE_FIELD + 1 else 0
        self.world.play.objs[STONE_GUID] = obj
        self.world.play.inventory.return_value = [(255, 3, STONE_GUID, healthstone.ITEM, 1)]

    def well(self, guid, owner):
        self.world.play.objs[guid] = Mock(guid=guid, kind="go", entry=healthstone.WELL_ENTRY,
                                         go_type=22, go_flags=0, position=Mock(return_value=self.world.pos),
                                         u64=Mock(return_value=owner))

    def test_create_requires_a_bag_receipt_even_when_cast_succeeds(self):
        self.world.casts.run.return_value = {"status": "executed"}
        self.assertEqual(self.command("create")["status"], "item_unconfirmed")
        self.world.play._wait.side_effect = lambda *_: self.stone(3)
        result = self.command("create")
        self.assertEqual(result["status"], "created")
        self.assertEqual(result["healthstone"]["charges"], 3)

    def test_placement_observes_new_owned_well(self):
        self.well(WELL_GUID, CHARACTER)
        self.world.casts.run.return_value = {"status": "executed"}

        def wait(ready, timeout):
            self.assertFalse(ready())
            self.well(41, OWNER)
            self.assertFalse(ready())
            self.well(42, CHARACTER)
            self.assertTrue(ready())

        self.world.play._wait.side_effect = wait
        result = self.command("place-well")
        self.assertEqual(result["status"], "well_placed")
        self.assertEqual(result["well"]["guid"], "42")

    def test_preview_and_party_access_precede_interaction(self):
        self.well(WELL_GUID, OWNER)
        self.assertEqual(self.command("take", str(WELL_GUID))["status"], "outside_group")
        self.world.party.group = {"members": [{"guid": str(OWNER)}]}
        self.assertEqual(self.command("take", str(WELL_GUID), "preview=1")["status"], "ready")
        self.world.gameobject_use.assert_not_called()

    def test_take_refills_the_same_stone_and_skips_a_full_one(self):
        self.well(WELL_GUID, OWNER)
        self.world.party.group = {"members": [{"guid": str(OWNER)}]}
        self.stone(2)
        self.world.play._wait.side_effect = lambda *_: self.stone(3)
        result = self.command("take", str(WELL_GUID))
        self.assertEqual(result["status"], "refilled")
        self.assertEqual(result["healthstone"]["guid"], str(STONE_GUID))
        self.assertEqual(result["healthstone"]["charges"], 3)
        self.assertEqual(self.command("take", str(WELL_GUID))["status"], "already_full")
        self.world.gameobject_use.assert_called_once_with(WELL_GUID)
