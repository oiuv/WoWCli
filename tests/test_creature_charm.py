import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay.pets import creature_charm, orders, warlock_summon


class CreatureCharmTests(unittest.TestCase):
    def setUp(self):
        self.me = Mock(guid=1)
        self.unit = Mock(guid=2, kind="unit", entry=202)
        self.unit.u64.return_value = 1
        self.play = Mock(pending_worldport=None, vehicle=False, objs={1: self.me, 2: self.unit},
                         control_bar=SimpleNamespace(owner=2))
        self.play.me.return_value = self.me
        self.play.is_dead.return_value = self.play.on_taxi.return_value = False
        self.play.combat.auras = {}
        self.world = SimpleNamespace(play=self.play, char_guid=1, map_id=0, _mguid=lambda: 1)

    def test_release_never_uses_the_summoned_pet_or_other_charm(self):
        for guid in (0, 2):
            self.me.u64.return_value = guid
            result = creature_charm._run(self.world, "control-undead", "release", False, 3, 6, 7, 8, 9)
            self.assertFalse(result["request_sent"])
        self.play.pet_action.assert_not_called()

    def test_release_requires_all_three_control_signals_to_clear(self):
        self.me.u64.return_value = 2
        self.play.combat.auras = {2: {0: (0, {"spell_id": 111673, "caster_guid": "1", "remaining_ms": None})}}

        def wait(done, timeout, step):
            self.me.u64.return_value = 0
            self.assertFalse(done())
            self.play.combat.auras.clear()
            self.assertFalse(done())
            self.play.control_bar = None
            return done()

        self.play._wait.side_effect = wait
        result = creature_charm._run(self.world, "control-undead", "release", False, 3, 6, 7, 8, 9)
        self.assertEqual(result["status"], "released")
        self.play.pet_action.assert_called_once_with(2, orders.ABANDON)

    def test_warlock_dismiss_never_sends_a_hunters_pet_order(self):
        self.world.char_class = 3
        self.me.u64.return_value = 2
        result = warlock_summon._dismiss(self.world, 2, 8)
        self.assertEqual(result["status"], "wrong_class")
        self.play.pet_action.assert_not_called()
