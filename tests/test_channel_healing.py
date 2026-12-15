import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay.cast_control import SpellActivity
from wowcli.gameplay.channel_healing import ChannelHealing


class ChannelHealingTests(unittest.TestCase):
    def setUp(self):
        self.tracker = ChannelHealing()
        self.play = SimpleNamespace(
            me=Mock(), is_dead=lambda: False, on_taxi=lambda: False, pending_worldport=None,
            known_spells={740}, spellbook_seen=True, cast_control=SimpleNamespace(active=None), _wait=Mock(),
        )
        self.world = SimpleNamespace(play=self.play, char_guid=7, map_id=0, pos=(0, 0, 0),
                                     _mguid=lambda: 7, casts=Mock())
        self.activity = SpellActivity("channel", 740, None, 8000, 0)

    def start(self):
        def run(world, spell, target, timeout, check_cooldown):
            self.play._wait.side_effect = lambda condition, timeout, step: (
                self.tracker.observe_activity(self.activity) or condition()
            )
            return {"status": "executed", "cast_sequence": 9}

        self.world.casts.run.side_effect = run
        return self.tracker._start(self.world, 740, False, 5)

    def test_cast_returns_at_channel_start_and_shutdown_stops_recording(self):
        started = self.start()
        self.assertEqual(started["status"], "channeling")
        self.assertEqual(started["activity"]["cast_sequence"], 9)
        event = {"type": "heal", "source_guid": "7", "target_guid": "9", "spell_id": 44203,
                 "method": "spell", "effective_amount": 20, "overheal": 0, "absorbed": 0}
        self.tracker.observe_heal(self.world, event)
        self.tracker.observe_heal(self.world, dict(event, method="periodic", effective_amount=7))
        self.tracker.observe_heal(self.world, dict(event, source_guid="8"))
        self.tracker.observe_heal(self.world, dict(event, spell_id=64844))
        self.activity.outcome = "ended"
        self.tracker.observe_heal(self.world, event)
        state = self.tracker._state(self.world)
        self.assertEqual(state["status"], "ended")
        self.assertEqual(state["effective_amount"], 27)
        self.assertEqual(state["recipients"][0]["tick_count"], 2)

    def test_wait_timeout_leaves_an_interrupted_channel_queryable(self):
        self.start()
        self.play._wait.side_effect = lambda condition, timeout, step: condition()
        state = self.tracker._state(self.world, wait=1)
        self.assertEqual(state["status"], "channeling")
        self.assertTrue(state["wait_timed_out"])
        self.activity.outcome = "interrupted"
        self.assertEqual(self.tracker._state(self.world)["status"], "interrupted")
