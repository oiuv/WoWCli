import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import blink


class BlinkTests(unittest.TestCase):
    def setUp(self):
        combat = SimpleNamespace(auras={}, blocking_cooldown=Mock(return_value=None))
        self.play = SimpleNamespace(combat=combat, me=lambda: object(),
                                    pending_worldport=None, is_dead=lambda: False, on_taxi=lambda: False,
                                    known_spells={blink.SPELL}, spellbook_seen=True, _wait=Mock())
        self.world = SimpleNamespace(play=self.play, char_guid=7, map_id=0, pos=(1, 2, 3), orientation=0,
                                     _mguid=lambda: 7, casts=Mock(), client_catalog=None, spell_charges=Mock())
        self.world.spell_charges.snapshot.return_value = {"charges": []}
        self.play.teleport_arrival = {"kind": "same_map", "map_id": 0, "position": (1, 2, 3)}
        self.world.casts.run.return_value = {"status": "executed", "spell_id": blink.SPELL}

    def test_prior_teleport_does_not_confirm_blink(self):
        report = blink._run(self.world, False, 1)
        self.assertEqual(report["status"], "arrival_unconfirmed")

    def test_fresh_teleport_reports_actual_distance(self):
        def teleport(*args, **options):
            self.play.teleport_arrival = {"kind": "same_map", "map_id": 0, "position": (12, 2, 3)}
            return {"status": "executed", "spell_id": blink.SPELL}

        self.world.casts.run.side_effect = teleport
        report = blink._run(self.world, False, 1)
        self.assertEqual(report["status"], "arrived")
        self.assertEqual(report["distance_yards"], 11.0)

    def test_default_blink_shows_full_cooldown_from_its_charge_timer(self):
        self.world.spell_charges.snapshot.return_value = {"charges": [
            {"consumed": 1, "next_charge_remaining_ms": 12000, "source": "estimated"}]}
        report = blink._run(self.world, True, 1)
        self.assertEqual(report["status"], "cooldown")
        self.assertEqual(report["cooldown"]["remaining_ms"], 12000)
        self.world.casts.run.assert_not_called()

    def test_glyph_uses_its_observed_charge_limit(self):
        self.play.combat.auras = {7: {0: (time.monotonic(), {
            "spell_id": blink.RAPID_DISPLACEMENT, "caster_guid": "7", "remaining_ms": None,
            "effect_mask": 3, "effect_amounts": [2.0, -14999.0],
        })}}
        row = {"consumed": 1, "next_charge_remaining_ms": 9000, "source": "estimated"}
        self.world.spell_charges.snapshot.return_value = {"charges": [row]}
        report = blink._run(self.world, True, 1)
        self.assertEqual(report["status"], "ready")
        self.assertEqual(report["charges_before"]["available"], 1)
        row["consumed"] = 2
        report = blink._run(self.world, False, 1)
        self.assertEqual(report["status"], "charges_depleted")
        self.world.casts.run.assert_not_called()
