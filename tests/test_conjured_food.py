import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import conjured_food


OWNER_FIELD = 8
LEVEL_FIELD = 16
CHARACTER = 10
OWNER = 20
TABLE = 40


class ConjuredFoodTests(unittest.TestCase):
    def setUp(self):
        play = Mock(known_spells={conjured_food.CONJURE, conjured_food.PLACE_TABLE},
                    spellbook_seen=True, pending_worldport=None, objs={})
        play.me.return_value.u32.return_value = 90
        play.item_count.return_value = 0
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.combat.blocking_cooldown.return_value = None
        play.objects_of.side_effect = lambda entry, kinds: [obj for obj in play.objs.values() if obj.entry == entry]
        self.world = SimpleNamespace(play=play, char_guid=CHARACTER, map_id=0, pos=(1, 2, 3),
                                     party=SimpleNamespace(group=None), on_transport=False,
                                     client_catalog=Mock(), casts=Mock(), gameobject_use=Mock(),
                                     _mguid=lambda: CHARACTER)

    def command(self, verb, *args):
        pos = [arg for arg in args if "=" not in arg]
        opts = dict(arg.split("=", 1) for arg in args if "=" in arg)
        with patch.object(conjured_food, "emit_data") as emit:
            conjured_food.execute(self.world, verb, args, pos, opts, LEVEL_FIELD, OWNER_FIELD)
        return emit.call_args.args[2]

    def table(self, guid, owner, entry=211363):
        self.world.play.objs[guid] = Mock(guid=guid, kind="go", entry=entry, go_type=22, go_flags=0,
                                         position=Mock(return_value=self.world.pos), u64=Mock(return_value=owner))

    def test_personal_preview_selects_level_tier_without_casting(self):
        for level, item in ((33, 65500), (74, 43518), (80, 43523), (85, 65499), (90, 80610)):
            with self.subTest(level=level):
                self.world.play.me.return_value.u32.return_value = level
                result = self.command("conjure-refreshment", "preview=1")
                self.assertEqual(result["status"], "ready")
                self.assertEqual(result["item_id"], item)
        self.world.casts.run.assert_not_called()

    def test_cast_requires_the_expected_new_food_in_bags(self):
        self.world.casts.run.return_value = {"status": "executed"}
        self.assertEqual(self.command("conjure-refreshment")["status"], "item_unconfirmed")

        def wait(ready, timeout):
            self.assertFalse(ready())
            self.world.play.item_count.side_effect = lambda item: 20 if item == 80610 else 0
            self.assertTrue(ready())

        self.world.play._wait.side_effect = wait
        result = self.command("conjure-refreshment")
        self.assertEqual((result["status"], result["received"]), ("received", 20))

    def test_place_confirms_new_owned_table(self):
        self.world.casts.run.return_value = {"status": "executed"}
        self.table(TABLE, CHARACTER)

        def wait(ready, timeout):
            self.assertFalse(ready())
            self.table(41, OWNER)
            self.assertFalse(ready())
            self.table(42, CHARACTER, entry=186812)
            self.assertTrue(ready())

        self.world.play._wait.side_effect = wait
        result = self.command("refreshment-table", "place")
        self.assertEqual((result["status"], result["table"]["guid"]), ("table_placed", "42"))
        self.assertEqual(result["table"]["item_id"], 34062)

    def test_take_checks_access_and_confirms_a_partial_serving(self):
        self.table(TABLE, OWNER, entry=207386)
        self.assertEqual(self.command("refreshment-table", "take", str(TABLE))["status"], "outside_group")
        self.world.party.group = {"members": [{"guid": str(OWNER)}]}
        seen = self.command("refreshment-table")
        self.assertEqual(seen["tables"][0]["item_id"], 43523)
        self.assertEqual(self.command("refreshment-table", "take", str(TABLE), "preview=1")["status"], "ready")
        self.world.gameobject_use.assert_not_called()

        self.world.play.item_count.side_effect = [19, 20]
        result = self.command("refreshment-table", "take", str(TABLE))
        self.assertEqual((result["status"], result["received"]), ("received", 1))
        self.world.gameobject_use.assert_called_once_with(TABLE)
