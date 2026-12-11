import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import TrackedObject
from wowcli.gameplay import combat_state, murozond


class HourglassTests(unittest.TestCase):
    def setUp(self):
        glass = SimpleNamespace(guid=29, kind="go", entry=murozond.HOURGLASS, position=lambda: (1, 2, 3), u32=lambda *a: 0)
        self.combat = combat_state.CombatState()
        self.sands = time.monotonic() - 1
        self.combat.auras[5] = {1: (self.sands, {"spell_id": murozond.SANDS})}
        play = SimpleNamespace(combat=self.combat, objs={29: glass},
                               nearest=lambda entry, *a, **k: glass if entry == murozond.HOURGLASS else None,
                               pending_worldport=None, flight=SimpleNamespace(airborne=False),
                               is_dead=lambda: False, on_taxi=lambda: False, vehicle=None, _wait=Mock())
        self.world = SimpleNamespace(play=play, char_guid=5, pos=(1, 2, 3), on_transport=False,
                                     map_id=murozond.MAP_ID, gameobject_use=Mock(), pump=Mock())

    def power(self, charges, timestamp):
        self.combat.power[5] = {murozond.ALTERNATE_POWER: charges}
        self.combat.power_seen_at[5] = {murozond.ALTERNATE_POWER: timestamp}

    def test_only_murozond_distortion_bombs_are_included(self):
        def bomb(guid, caster, spell):
            obj = TrackedObject(guid, 6)
            obj.fields[murozond.DYN_CASTER] = caster & 0xFFFFFFFF
            obj.fields[murozond.DYN_CASTER + 1] = caster >> 32
            obj.fields[murozond.DYN_SPELL] = spell
            obj.pos = (4, 5, 6)
            return obj

        boss = SimpleNamespace(guid=0xF130D4A000004315)
        own = bomb(31, boss.guid, murozond.DISTORTION_BOMB)
        other = bomb(32, 2, murozond.DISTORTION_BOMB)
        other_spell = bomb(33, boss.guid, 123)
        self.world.play.objs.update({obj.guid: obj for obj in (own, other, other_spell)})
        self.assertEqual(murozond._bombs(self.world, boss), {"31": own.pos})

    def test_stale_zero_does_not_hide_a_new_hourglass_encounter(self):
        self.power(0, self.sands - 1)
        self.assertIsNone(murozond._charges(self.world))

        def wait(condition, timeout, step):
            self.assertFalse(condition())
            self.power(4, time.monotonic())
            self.assertTrue(condition())

        self.world.play._wait.side_effect = wait
        result = murozond._rewind(self.world, 19, lambda: 6)
        self.assertEqual(result["status"], "rewind_observed")
        self.assertIsNone(result["charges_before"])
        self.assertEqual(result["charges_after"], 4)
        self.world.gameobject_use.assert_called_once_with(29, report=True)

    def test_observed_zero_blocks_another_request(self):
        self.power(0, time.monotonic())
        self.assertEqual(murozond._rewind(self.world, 19, lambda: 6), {"status": "no_charges"})
        self.world.gameobject_use.assert_not_called()

    def test_old_power_update_does_not_confirm_a_request(self):
        self.power(4, time.monotonic() - 0.5)
        self.world.play._wait.side_effect = lambda condition, *_a, **_kw: self.assertFalse(condition())
        result = murozond._rewind(self.world, 19, lambda: 6)
        self.assertEqual(result["status"], "rewind_unconfirmed")
        self.assertEqual(result["charges_after"], 4)
