import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import lockpicking, loot


class LockpickingTests(unittest.TestCase):
    def setUp(self):
        self.bag_item = SimpleNamespace(entry=4632, flags=0, u32=lambda _: self.bag_item.flags)
        self.chest = SimpleNamespace(guid=400, entry=501, kind="go", go_type=3, go_flags=2,
                                     position=lambda: (5., 0., 0.))
        self.player = SimpleNamespace(known_spells={1804}, me=object, is_dead=lambda: False,
                                      inventory=lambda: [(255, 25, 303, 4632, 1)],
                                      objs={303: self.bag_item, 400: self.chest},
                                      _wait=lambda check, timeout: check())
        templates = SimpleNamespace(fetch=Mock(),
                                    records={4632: SimpleNamespace(name="Lockbox", lock_id=5, flags=loot.HAS_LOOT)})
        self.world = SimpleNamespace(play=self.player, char_guid=7, map_id=0, pos=(4., 0., 0.),
                                     on_transport=False, loot_state=loot.LootSession(), item_templates=templates,
                                     quest_discovery=SimpleNamespace(prime_givers=Mock(), game_objects={
                                         501: {"name": "Chest", "lock_id": 23}}),
                                     client_catalog=SimpleNamespace(lock_skills=lambda key: [(1, key)]),
                                     casts=Mock(), emit=Mock())

    def run_lockpick(self, positional, options=None):
        options = options or {}
        args = [*positional, *(f"{key}={value}" for key, value in options.items())]
        cli.run_verb(self.world, None, "lockpick " + " ".join(args), strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_owned_lockbox_requires_observing_unlock_before_reporting_success(self):
        choice = ["item", "255", "25"]
        preview = self.run_lockpick(choice, {"preview": "1"})
        self.assertEqual((preview["status"], preview["required_rank"]), ("ready", 5))
        self.world.casts.run.assert_not_called()

        self.world.casts.run.return_value = {"status": "executed"}
        self.assertEqual(self.run_lockpick(choice)["status"], "unconfirmed")

        def unlock(*args, **kwargs):
            self.assertEqual(kwargs["item_target"], 303)
            self.bag_item.flags = lockpicking.ITEM_UNLOCKED
            return {"status": "executed"}

        self.world.casts.run.side_effect = unlock
        result = self.run_lockpick(choice)
        self.assertEqual(result["status"], "unlocked")
        self.assertFalse(result["locked"])
        self.assertFalse(self.run_lockpick(choice)["request_sent"])

    def test_chest_requires_rogue_spell_and_reports_matching_loot_window(self):
        choice = ["go", "400"]
        self.player.known_spells.clear()
        self.assertEqual(self.run_lockpick(choice)["status"], "spell_not_known")
        self.world.casts.run.assert_not_called()
        self.player.known_spells.add(1804)

        def unlock(world, spell, guid, timeout, **options):
            self.assertEqual((spell, guid), (1804, 400))
            self.chest.go_flags = 0
            world.loot_state.windows[400] = {"source_guid": 400}
            return {"status": "executed"}

        self.world.casts.run.side_effect = unlock
        result = self.run_lockpick(choice)
        self.assertEqual((result["status"], result["loot_source_guid"]), ("loot_open", "400"))
        self.assertEqual(result["go_flags"], 0)
        self.assertFalse(result["locked"])
        self.assertTrue(self.world.loot_state.windows)
