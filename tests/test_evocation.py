import unittest
from types import SimpleNamespace
from unittest.mock import patch

from wowcli.gameplay import evocation
from wowcli.gameplay.cast_control import SpellActivity


class EvocationTests(unittest.TestCase):
    def setUp(self):
        timer = patch.object(evocation.time, "monotonic", return_value=10.0)
        self.clock = timer.start()
        self.addCleanup(timer.stop)
        self.tracker = evocation.Evocation(1, 2)
        self.unit = SimpleNamespace(fields={1: 1000, 2: 5000}, health=200, max_health=800)
        self.buff = {"spell_id": evocation.INVOKERS_ENERGY, "caster_guid": "4",
                     "remaining_ms": 30000, "stacks_or_charges": 0}
        self.charge = dict(self.buff, spell_id=evocation.ARCANE_CHARGE)
        self.slots = {2: (9.0, self.buff), 3: (9.0, self.charge)}
        self.activity = SpellActivity("channel", evocation.SPELL, 5, 3000, 13.0)
        play = SimpleNamespace(me=lambda: self.unit, pending_worldport=None,
                               combat=SimpleNamespace(auras={4: self.slots}),
                               cast_control=SimpleNamespace(active=self.activity))
        self.world = SimpleNamespace(char_guid=4, map_id=0, play=play)
        self.channel = evocation.Channel(4, 0, 12.0, {"invocation": True, "glyph_active": True},
                                         self.tracker._resources(self.unit), (2, 9.0, self.buff), True,
                                         cast_sequence=5)
        self.tracker.last = self.channel

    def test_rune_talent_replaces_evocation_even_if_both_spell_ids_are_listed(self):
        play = self.world.play
        play.known_spells = {evocation.SPELL, evocation.rune_of_power.SPELL}
        play.is_dead = play.on_taxi = lambda: False
        self.world._mguid = lambda: self.world.char_guid
        for preview in (False, True):
            report = self.tracker._start(self.world, preview, 5)
            self.assertEqual(report["status"], "spell_replaced")
            self.assertEqual(report["replacement_command"], "rune-of-power")
            self.assertFalse(report["request_sent"])

    def test_records_fresh_buff_and_freezes_samples_after_channel_ends(self):
        self.tracker.observe(self.world)
        self.assertEqual(self.channel.snapshot()["status"], "channeling")
        self.assertIsNone(self.channel.buff)
        self.activity.outcome = "ended"
        self.world.play.cast_control.active = None
        self.clock.return_value = 13.0
        self.tracker.observe(self.world)
        self.slots.pop(3)
        self.slots[2] = (13.1, dict(self.buff, remaining_ms=60000))
        self.unit.fields[1] = 3500
        self.clock.return_value = 13.2
        self.tracker.observe(self.world)
        self.unit.fields[1] = 4500
        self.clock.return_value = 14.0
        self.tracker.observe(self.world)
        info = self.channel.snapshot()
        self.assertEqual(info["mana_change"], 2500)
        self.assertTrue(info["arcane_charge_removed"])
        self.assertEqual(info["invokers_energy_gained"]["slot"], 2)

    def test_interrupted_channel_filters_foreign_and_late_healing(self):
        self.tracker.observe(self.world)
        self.activity.outcome = "interrupted"
        self.clock.return_value = 11.0
        self.tracker.observe(self.world)
        row = {"type": "heal", "spell_id": evocation.SPELL, "source_guid": "4", "target_guid": "4",
               "effective_amount": 80}
        self.tracker.observe_effect(self.world, {"type": "kill", "source_guid": "4", "target_guid": "5"})
        self.tracker.observe_effect(self.world, dict(row, source_guid="5"))
        self.clock.return_value = 12.0
        self.tracker.observe_effect(self.world, row)
        info = self.channel.snapshot()
        self.assertEqual(info["status"], "interrupted")
        self.assertIsNone(info["invokers_energy_gained"])
        self.assertEqual(info["heals"], [])
