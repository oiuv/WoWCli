import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import gathering, loot


class GatheringTests(unittest.TestCase):
    def test_unreachable_node_leaves_session_open_without_casting(self):
        node = SimpleNamespace(guid=41, entry=1618, kind="go",
                               u32=lambda field: {10: 3 << 8, 11: 0}[field],
                               position=lambda: (12.0, 20.0, 30.0))
        play = SimpleNamespace(me=Mock(return_value=object()), is_dead=Mock(return_value=False),
                               objs={41: node}, walk_to=Mock(return_value="stuck"), known_spells={2366})
        world = SimpleNamespace(play=play, loot_state=loot.LootSession(), casts=Mock(),
                                quest_discovery=SimpleNamespace(game_object=Mock(return_value={
                                    "lock_id": 3, "name": "Peacebloom"
                                })),
                                client_catalog=SimpleNamespace(lock_skills=Mock(return_value=[(2, 0)])))

        result = gathering.gather(world, None, 10, 11, 12, 41)

        self.assertEqual(result["status"], "approach_failed")
        self.assertEqual(play.walk_to.call_args.kwargs["fail"], "return")
        world.casts.run.assert_not_called()
        self.assertIsNone(world.loot_state.requested)
