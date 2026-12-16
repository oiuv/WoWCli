import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import ember_tap as ember


class EmberTapTests(unittest.TestCase):
    def test_checks_observed_ember_balance_before_casting(self):
        me = SimpleNamespace(health=40, max_health=100, fields={103: 9, 113: 40})
        play = Mock(known_spells={ember.SPELL}, talent_layout=None, pending_worldport=None)
        play.me.return_value = me
        play.is_dead.return_value = play.on_taxi.return_value = False
        play.cast_control.active = None
        play.combat.auras = {}
        world = SimpleNamespace(play=play, char_guid=10, map_id=0, _mguid=lambda: 10, casts=Mock())

        result = ember._run(world, (100, 110), False, 13)
        self.assertEqual(result["status"], "insufficient_embers")
        self.assertEqual(result["before"]["ember_units"], 9)
        self.assertFalse(result["request_sent"])
        world.casts.run.assert_not_called()

    def test_periodic_observation_uses_the_replaced_aura_and_its_removal(self):
        play = Mock()
        play.is_dead.return_value = False
        log = SimpleNamespace(started=5.0, events=[])
        world = SimpleNamespace(play=play, char_guid=10, combat_log=log)
        aura_data = {"effect_mask": 4, "remaining_ms": 10000, "stacks_or_charges": 0}
        previous = (2, 6.0, aura_data)
        fresh = (2, 7.0, aura_data)
        template = {"type": "heal", "method": "periodic", "source_guid": "10",
                    "target_guid": "10", "spell_id": ember.SPELL}
        log.events = [
            dict(template, sequence=2, time_ms=1999),
            dict(template, sequence=3, time_ms=2910),
            dict(template, sequence=4, time_ms=3000, source_guid="12"),
        ]
        current = previous
        now = 7.0

        def wait(check, timeout, step):
            nonlocal current, now
            self.assertFalse(check())
            current = fresh
            self.assertFalse(check())
            now = 17.0
            current = None
            self.assertFalse(check())
            now = 17.3
            self.assertTrue(check())

        play._wait.side_effect = wait
        with (patch.object(ember, "_periodic_aura", side_effect=lambda world: current),
              patch.object(ember.time, "monotonic", side_effect=lambda: now)):
            heals, aura, end = ember._watch(world, previous, 1, 20, lambda: True)
        self.assertEqual(end, "aura_ended")
        self.assertEqual(aura["slot"], 2)
        self.assertEqual([row["sequence"] for row in heals], [3])
