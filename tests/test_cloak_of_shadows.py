from types import SimpleNamespace
import unittest
from unittest.mock import patch

from wowcli.gameplay import cloak_of_shadows, talents
from wowcli.gameplay.combat_log import CombatLog


class CloakOfShadowsTests(unittest.TestCase):
    def test_preview_reads_glyph_and_preserves_unknown_layout(self):
        play = SimpleNamespace(talent_layout=None)
        world = SimpleNamespace(play=play)
        with patch.object(cloak_of_shadows.auras, "active_self_aura", return_value=None):
            self.assertIsNone(cloak_of_shadows.preview(world)["expected_physical_reduction_pct"])
            play.talent_layout = talents.TalentLayout(0, (talents.TalentGroup(259, (), (734,)),))
            self.assertEqual(cloak_of_shadows.preview(world)["expected_physical_reduction_pct"], 40)

    def test_incoming_spell_go_records_miss_resist_and_immunity_for_self(self):
        world = SimpleNamespace(char_guid=8)
        log = CombatLog()
        cast = {"caster_guid": "4", "spell_id": 133, "cast_sequence": 18, "server_time_ms": 49,
                "misses": [{"guid": "8", "reason": 1}, {"guid": "8", "reason": 2}, {"guid": "8", "reason": 7},
                           {"guid": "12", "reason": 1}, {"guid": "8", "reason": 3}]}
        with patch.object(log, "record") as record:
            log.observe_cast_outcomes(world, cast)
        events = [call.args[3] for call in record.call_args_list]
        self.assertEqual([event["reason_name"] for event in events], ["MISS", "RESIST", "IMMUNE"])
        self.assertTrue(all(event["method"] == "spell_go" for event in events))
