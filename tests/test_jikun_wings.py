import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import jikun_wings as wings


class JiKunWingsTests(unittest.TestCase):
    def test_activation_requires_observed_charge_consumption(self):
        wing = {"spell_id": wings.ENCOUNTER_WINGS, "stacks_or_charges": 4}
        flying = {"spell_id": wings.ENCOUNTER_FLIGHT}
        combat = SimpleNamespace(auras={19: {}}, snapshot=Mock(), blocking_cooldown=Mock(return_value=None))
        combat.snapshot.side_effect = lambda _: {"auras": [wing]}
        play = SimpleNamespace(combat=combat, flight=SimpleNamespace(authorized=False), _wait=Mock())
        world = SimpleNamespace(map_id=1098, char_guid=19, play=play, casts=SimpleNamespace(run=Mock()))

        def cast(*args):
            combat.auras[19][1] = (0, flying)
            play.flight.authorized = True
            return {"status": "executed", "spell_id": wings.ENCOUNTER_FLIGHT}

        def observe_consumption(predicate, _timeout):
            self.assertFalse(predicate())
            wing["stacks_or_charges"] = 3
            return predicate()

        world.casts.run.side_effect = cast
        play._wait.side_effect = observe_consumption
        self.assertEqual(wings._activate(world, lambda: 8)["status"], "activated")
        world.casts.run.assert_called_once_with(world, wings.ENCOUNTER_FLIGHT, None, 8)
        self.assertEqual(wings._activate(world, lambda: 8)["status"], "already_active")
        world.casts.run.assert_called_once()
