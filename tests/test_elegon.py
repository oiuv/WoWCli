import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import elegon


def unit(guid, point, *, target=0):
    return SimpleNamespace(guid=guid, position=lambda: point, u64=lambda field: target,
                           alive=lambda: True, attackable=lambda: True)


class ElegonTests(unittest.TestCase):
    def setUp(self):
        self.platform = SimpleNamespace(u32=lambda field: 1)
        self.auras = {}
        self.charge = unit(90, (4028, 1902, 359), target=12)
        self.focus = unit(12, (3992.02, 1938.86, 359))
        self.play = SimpleNamespace(
            objs={90: self.charge, 12: self.focus}, combat=SimpleNamespace(auras=self.auras),
            objects_of=lambda entry, kinds: [self.charge] if entry == elegon.CHARGE else [self.focus],
            nearest=lambda entry, kinds, **kwargs: self.platform if entry == elegon.PLATFORM else None,
            face=Mock(), nav_path=Mock(side_effect=lambda start, end, **kwargs: ([start, end], 'ok')), walk_to=Mock(), _wait=Mock(), pending_worldport=None, is_dead=lambda: False,
            vehicle=False, flight=SimpleNamespace(airborne=False), on_taxi=lambda: False,
        )
        self.world = SimpleNamespace(
            play=self.play, map_id=elegon.MAP_ID, pos=(4061, 1907, 359), char_guid=1,
            on_transport=False, combat_log=SimpleNamespace(sequence=1, events=[]), casts=Mock(),
        )

    def test_charge_lane_uses_target_focus_instead_of_charge_position(self):
        targets = elegon._targets(self.world, 5)
        self.assertEqual(targets["charge"], [(self.charge, "southwest")])

    def test_accepts_named_lanes_and_rejects_negative_guids(self):
        self.assertEqual(elegon._parse(["focus", "77", "south-west"])[2], "southwest")
        with self.assertRaises(ValueError):
            elegon._parse(["focus", "77", "-12"])

    def test_despawn_does_not_confirm_a_charge_kill(self):
        self.world.casts.run.return_value = {"status": "executed"}
        self.play._wait.side_effect = lambda *_args, **_kwargs: self.play.objs.pop(90)
        result = elegon._strike(self.world, "charge", 77, "southwest", 5, lambda: 10)
        self.assertEqual(result["status"], "impact_unconfirmed")
        self.world.casts.run.assert_called_once_with(self.world, 77, 90, 8.0)

    def test_clear_checks_native_platform_state_and_aura_removal(self):
        self.auras[1] = {1: (0, {"spell_id": elegon.TOUCH}),
                         2: (0, {"spell_id": elegon.OVERCHARGED})}
        self.platform.u32 = lambda field: 0
        self.assertEqual(elegon._clear_overcharge(self.world, 5, lambda: 12)["status"], "platform_not_ready")
        self.play.walk_to.assert_not_called()

        self.platform.u32 = lambda field: 1

        def walk_out(goal, *_args, **kwargs):
            self.assertEqual(kwargs['pathfinder'](self.world.pos, goal()), ([goal()], 'ok'))
            self.world.pos = goal()

        def aura_packets(condition, *_args, **_kwargs):
            self.auras[1].pop(1)
            self.assertFalse(condition())
            self.auras[1].pop(2)
            self.assertTrue(condition())

        self.play.walk_to.side_effect = walk_out
        self.play._wait.side_effect = aura_packets
        self.assertEqual(elegon._clear_overcharge(self.world, 5, lambda: 12)["status"], "overcharge_cleared")
