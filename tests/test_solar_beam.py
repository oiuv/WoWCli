import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import interrupts, solar_beam, spell_areas


CHANNEL_FIELD, FACTION_FIELD = 2, 3


def unit(guid, x, faction, channel=0):
    fields = {CHANNEL_FIELD: channel, FACTION_FIELD: faction}
    return SimpleNamespace(guid=guid, entry=95, kind="unit", alive=lambda: True, attackable=lambda: True,
                           u32=lambda field: fields.get(field, 0), combat_reach=1.5,
                           position=lambda: (x, 0, 0))


class SolarBeamTests(unittest.TestCase):
    def setUp(self):
        self.enemy = unit(10, 5, 17, channel=133)
        self.play = Mock(objs={10: self.enemy}, known_spells={78675}, pending_worldport=None,
                         cast_control=SimpleNamespace(units={}))
        self.play.me.return_value = unit(7, 0, 1)
        self.play.is_dead.return_value = self.play.on_taxi.return_value = False
        self.play.combat.blocking_cooldown.return_value = None
        self.play._wait.side_effect = lambda condition, timeout, step: condition()
        combat = self.play.combat
        combat.auras = {}
        combat.snapshot.side_effect = lambda guid: {"auras": [row for _, row in combat.auras.get(guid, {}).values()]}
        self.world = SimpleNamespace(play=self.play, char_guid=7, map_id=0, pos=(0, 0, 0), _mguid=lambda: 7,
                                     resolve_target=int, casts=Mock(), client_catalog=None,
                                     interrupts=interrupts.Interrupts())

    def run_beam(self, if_spell=None, preview=False):
        return solar_beam._run(self.world, "10", if_spell, preview, 5, CHANNEL_FIELD, FACTION_FIELD)

    def test_guard_uses_current_cast_and_sends_nothing_on_mismatch(self):
        result = self.run_beam(if_spell=145)
        self.assertEqual(result["status"], "different_spell")
        self.assertEqual(result["observed_spell_id"], 133)
        self.assertFalse(result["request_sent"])
        self.world.casts.run.assert_not_called()

    def test_records_only_own_fresh_silence_and_matching_interrupt(self):
        self.play.objs.update({11: unit(11, 7, 17), 12: unit(12, 8, 1)})
        aura = {"spell_id": 81261, "slot": 0, "caster_guid": "7", "remaining_ms": None}
        self.play.combat.auras[11] = {0: (time.monotonic() - 8, aura)}
        event = {"spell_id": 97547, "caster_guid": "7", "target_guid": "10", "interrupted_spell_id": 133}

        def cast(*args, **kwargs):
            self.play.objs[40] = SimpleNamespace(
                guid=40, kind="area-trigger", position=self.enemy.position,
                u64=lambda field: 7 if field == spell_areas.CASTER else 0,
                u32=lambda field: {spell_areas.SPELL_ID: 78675, spell_areas.DURATION: 8000}.get(field, 0),
            )
            self.play.combat.auras[10] = {0: (time.monotonic(), aura)}
            self.world.interrupts.observe(event)
            self.world.interrupts.observe(dict(event, spell_id=93985))
            self.world.interrupts.observe(dict(event, target_guid="11"))
            return {"status": "executed", "hits": ["10", "11"]}

        self.world.casts.run.side_effect = cast
        result = self.run_beam(if_spell=133)
        self.assertEqual(result["status"], "partially_silenced")
        self.assertEqual(result["beam"]["guid"], "40")
        self.assertEqual(result["interrupt_status"], "interrupted")
        self.assertEqual(result["interrupt"], event)
        self.assertEqual([row["guid"] for row in result["silenced"]], ["10"])
        self.assertEqual(result["unconfirmed_guids"], ["11"])
        self.assertIsNone(self.world.interrupts.recording)
