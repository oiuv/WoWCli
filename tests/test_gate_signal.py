import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import gate_signal


class GateSignalTests(unittest.TestCase):
    def test_signal_reports_arrival_and_new_credit_independently(self):
        signal = SimpleNamespace(guid=1, u32=lambda field: 0)
        quest_log = {gate_signal.QUEST: {"counts": [0]}}
        play = SimpleNamespace(quest_log=lambda: quest_log, quest_status=lambda quest: "incomplete")
        world = SimpleNamespace(play=play, gameobject_use=Mock())
        arrival = {"position": gate_signal.SIGNAL.destination, "map_id": gate_signal.MAP_ID}

        def wait_for_credit(check, timeout):
            quest_log[gate_signal.QUEST]["counts"][0] = 1
            return check()

        play._wait = wait_for_credit
        with patch.object(gate_signal.travel, "_approach_interactive", return_value=(signal, None)), \
             patch.object(gate_signal.travel, "_portal_snapshot", return_value=(None, None)), \
             patch.object(gate_signal.travel, "_wait_arrival", return_value={"status": "arrived", "arrival": arrival}):
            result = gate_signal._light(world, 0, lambda: 10)
        self.assertEqual((result["status"], result["arrival"], result["quest"]["new_credit"]), ("lit", arrival, 1))
        world.gameobject_use.assert_called_once_with(1)

    def test_consumed_signal_does_not_send_a_second_use(self):
        signal = SimpleNamespace(guid=1, u32=lambda field: 0x10)
        world = SimpleNamespace(play=Mock(), gameobject_use=Mock())
        with patch.object(gate_signal.travel, "_approach_interactive", return_value=(signal, None)):
            self.assertEqual(gate_signal._light(world, 0, lambda: 10)["status"], "already_lit")
        world.gameobject_use.assert_not_called()
