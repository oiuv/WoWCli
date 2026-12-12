import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import loot, object_opening


def table(rows):
    fields = len(rows[0])
    header = struct.pack("<4s4I", b"WDBC", len(rows), fields, fields * 4, 0)
    return ClientTable(header + b"".join(struct.pack(f"<{fields}I", *row) for row in rows))


def catalog():
    lock = [0] * 33
    lock[0], lock[1], lock[9] = 1634, 2, 10
    effects = []
    for spell, effect, skill, difficulty in ((3365, 33, 5, 0), (6247, 33, 10, 0), (999, 33, 10, 0),
                                             (22810, 6, 10, 0), (6477, 33, 10, 1)):
        row = [0] * 30
        row[0], row[1], row[2], row[13], row[27] = spell, difficulty, effect, skill, spell
        effects.append(row)
    result = ClientCatalog()
    result.tables = {"lock": (table([lock]), "Lock.dbc"), "spell-effects": (table(effects), "SpellEffect.dbc")}
    return result


class ObjectOpeningTests(unittest.TestCase):
    def setUp(self):
        world = self.world = SimpleNamespace(client_catalog=catalog(), quest_discovery=Mock(), cast=Mock(),
                                             loot_state=loot.LootSession(), emit=Mock(), gameobject_use=Mock())
        world.quest_discovery.game_object.return_value = {"lock_id": 1634}
        world.play = cli.PlayState(world)
        world.play.known_spells = {3365, 999}
        world.play._wait = lambda check, timeout: check()
        self.obj = world.play.objs[7] = SimpleNamespace(entry=194107, guid=7, go_flags=0, u32=lambda field: 3 << 8)

    def test_unselectable_object_never_starts_use_or_opening(self):
        self.obj.go_flags = 0x30
        with self.assertRaisesRegex(ValueError, "not_selectable"):
            self.world.play.use_gameobject(self.obj)
        self.world.gameobject_use.assert_not_called()
        self.world.cast.assert_not_called()
        self.assertNotIn(self.obj.guid, self.world.play.used_go)

    def test_matches_the_lock_without_casting_an_unrelated_or_special_spell(self):
        world = self.world
        self.assertEqual(world.client_catalog.opening_spells(1634), {6247, 999})
        self.assertEqual(list(object_opening.candidates(world, 194107)), [(6247, "lock")])

        def cast(spell, guid):
            world.loot_state.windows[100] = {"source_guid": guid}

        world.cast.side_effect = cast
        for source in ("lock", "previous_loot"):
            self.assertTrue(world.play.use_gameobject(self.obj))
            world.cast.assert_called_once_with(6247, 7)
            self.assertEqual(json.loads(world.emit.call_args.kwargs["data"])["source"], source)
            world.cast.reset_mock()
        self.assertEqual(world.play.open_spell_ok, {194107: 6247})

    def test_missing_or_incompatible_tables_keep_the_known_spell_first(self):
        self.world.play.known_spells = {6478}
        for exc in (FileNotFoundError(), ValueError(), struct.error()):
            self.world.client_catalog.opening_spells = Mock(side_effect=exc)
            attempts = list(object_opening.candidates(self.world, 194107))
            self.assertEqual(attempts[0], (6478, "fallback"))
            self.assertEqual(len(attempts), len(object_opening.OPENING_SPELLS))

    def test_unrelated_loot_or_disappearing_object_never_teach_the_cache(self):
        world = self.world
        world.cast.side_effect = lambda *_: world.loot_state.windows.update({1: {"source_guid": 9}})
        world.play.use_gameobject(self.obj)
        self.assertFalse(world.play.open_spell_ok)
        world.cast.reset_mock()
        world.quest_discovery.game_object.side_effect = lambda *_: world.play.objs.clear()
        world.play.use_gameobject(self.obj)
        world.cast.assert_not_called()
