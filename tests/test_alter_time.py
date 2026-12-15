import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import alter_time


class AlterTimeTests(unittest.TestCase):
    def setUp(self):
        clock = patch.object(alter_time.time, "monotonic", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)
        self.now = 100.0
        self.unit = SimpleNamespace(health=800, fields={42: 450})
        self.combat = SimpleNamespace(auras={}, blocking_cooldown=Mock(return_value=None))
        self.play = SimpleNamespace(combat=self.combat, me=lambda: self.unit, pending_worldport=None,
                                    is_dead=lambda: False, on_taxi=lambda: False,
                                    known_spells={alter_time.SPELL}, spellbook_seen=True, _wait=Mock())
        self.world = SimpleNamespace(play=self.play, char_guid=7, map_id=0, pos=(1, 2, 3), orientation=2.5,
                                     _mguid=lambda: 7, casts=Mock(), client_catalog=None)
        self.tracker = alter_time.AlterTime(42)

    def aura(self, spell, duration=6000):
        return self.now, {"spell_id": spell, "caster_guid": "7", "max_duration_ms": duration,
                          "remaining_ms": duration, "stacks_or_charges": 1}

    def observe(self, slots):
        self.combat.auras[7] = slots
        self.tracker.observe_auras(self.world, slots)

    def begin(self):
        def arm(*args, **options):
            self.observe({**self.combat.auras.get(7, {}), 9: self.aura(alter_time.ARMED)})
            return {"status": "executed", "spell_id": alter_time.SPELL}

        self.world.casts.run.side_effect = arm
        result = self.tracker._cast(self.world, False, False, 4)
        self.assertEqual(result["status"], "armed")

    def teleport(self, position):
        self.world.pos = position
        self.tracker.observe_teleport(self.world, {"kind": "same_map", "map_id": 0, "position": position})

    def test_rewind_requires_a_fresh_teleport_and_follows_aura_changes(self):
        self.observe({2: self.aura(20, duration=30000)})
        self.begin()
        self.now += 2
        armed = self.combat.auras[7][9]
        self.observe({3: self.aura(30), 9: armed})
        self.world.pos = (12, 2, 3)
        self.unit.health = 650
        self.unit.fields[42] = 400
        self.now += 4
        self.teleport((1, 2, 3))  # A teleport can arrive before the aura removal.
        self.observe({4: self.aura(20, duration=30000)})
        self.unit.health = 800
        self.unit.fields[42] = 450
        self.now += 0.4
        report = self.tracker._status(self.world)
        self.assertEqual(report["status"], "rewind_confirmed")
        self.assertEqual(report["before"], report["after"])
        self.assertEqual([row["spell_id"] for row in report["auras"]["restored"]], [20])
        self.assertEqual([row["spell_id"] for row in report["auras"]["removed"]], [30])
        self.unit.health = 750
        self.assertEqual(self.tracker._status(self.world)["after"]["health"], 800)

    def test_stale_or_wrong_destination_teleport_does_not_confirm(self):
        self.begin()
        self.now += 1
        self.teleport((1, 2, 3))
        self.now += 4
        self.teleport((49, 2, 3))
        self.observe({})
        self.now += 1
        self.assertEqual(self.tracker._status(self.world)["status"], "ended_unconfirmed")

    def test_return_without_armed_aura_does_not_cast_the_base_spell(self):
        self.assertEqual(self.tracker._cast(self.world, True, False, 4)["status"], "not_armed")
        self.world.casts.run.assert_not_called()
