from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import pvp_alterac_supplies as supplies


class AlteracSuppliesTests(unittest.TestCase):
    def test_incomplete_supplies_do_not_open_the_quest_reward(self):
        play = SimpleNamespace(is_dead=lambda: False, vehicle=False, flight=SimpleNamespace(airborne=False),
                               pending_worldport=None, quest_log=lambda: {6982: {}},
                               quest_status=lambda _quest: "incomplete", item_count=lambda _item: 9)
        world = SimpleNamespace(map_id=30, pos=(0, 0, 0), play=play, on_transport=False,
                                pvp_match=SimpleNamespace(scoreboard=None))
        scoreboard = patch.object(supplies.pvp_scoreboard, "refresh_player", return_value={"team": "alliance"})
        with scoreboard, patch.object(supplies, "_quartermaster") as quartermaster:
            result = supplies._run(world, "coldtooth_mine", "turn-in", 15, 0)
        self.assertEqual(result["status"], "requirements_missing")
        self.assertEqual((result["quest_id"], result["item_entry"], result["count"]), (6982, 17542, 9))
        quartermaster.assert_not_called()
