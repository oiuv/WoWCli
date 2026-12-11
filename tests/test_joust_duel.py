import unittest
from types import SimpleNamespace

from wowcli.gameplay import joust_duel


class JoustDuelTests(unittest.TestCase):
    def test_victory_uses_the_selected_city_and_new_marks(self):
        guid = 9
        opponent = SimpleNamespace(u32=lambda field: 14, attackable=lambda: True)
        play = SimpleNamespace(vehicle_control_guid=8, combat=SimpleNamespace(auras={1: {}}),
                               objs={guid: opponent}, inventory=lambda: [(255, 1, 11, 45127, 3)])
        world = SimpleNamespace(map_id=571, char_guid=1, play=play)
        duel = joust_duel.Duel(100)
        duel.opponent_guid, duel.opponent_entry, duel.vehicle_guid = guid, 33561, 8
        duel.status = "starting"
        duel.reward_before = 3

        play.combat.auras[1][0] = (0, {"spell_id": 64805})
        self.assertEqual(duel.snapshot(world)["status"], "active")
        self.assertEqual(duel.snapshot(world)["reward_received"], 0)

        opponent.u32 = lambda field: 35
        self.assertEqual(duel.snapshot(world)["status"], "ended")
        self.assertIsNone(duel.target(world))

        play.combat.auras[1][1] = (0, {"spell_id": 64814})
        play.inventory = lambda: [(255, 1, 11, 45127, 4)]
        result = duel.snapshot(world)
        self.assertEqual((result["status"], result["reward_item"], result["reward_received"]),
                         ("won", 45127, 1))
        play.inventory = lambda: []
        self.assertEqual(duel.snapshot(world)["reward_received"], 1)
