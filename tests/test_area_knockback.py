import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import SPLINEFLAG_PARABOLIC, _MvSpline
from wowcli.gameplay import area_knockback, talents


class AreaKnockbackTests(unittest.TestCase):
    def setUp(self):
        self.unit = self.creature(2, (6, 0, 0))
        self.behind = self.creature(3, (-6, 0, 0))
        self.play = Mock(objs={2: self.unit, 3: self.behind}, pending_worldport=None, talent_layout=None,
                         known_spells={area_knockback.TYPHOON, area_knockback.THUNDERSTORM})
        self.play.combat.auras = {}
        self.play.combat.blocking_cooldown.return_value = None
        self.play.is_dead.return_value = False
        self.play.on_taxi.return_value = False
        self.world = SimpleNamespace(play=self.play, char_guid=1, map_id=0, pos=(0, 0, 0),
                                     orientation=0.0, _mguid=lambda: 1, client_catalog=None,
                                     casts=Mock())
        self.play._wait.side_effect = lambda condition, *args, **kwargs: condition()

    def creature(self, guid, position):
        unit = Mock(guid=guid, kind="unit", entry=94, combat_reach=1.5,
                    last_parabolic_spline=None, spline=None)
        unit.position.return_value = position
        return unit

    def test_preview_distinguishes_cone_and_radius_without_casting(self):
        self.play.objs[4] = self.creature(4, (20, 0, 0))
        self.play.objs[5] = self.creature(5, (6, 8, 0))
        view = {"attack_restrictions": [], "toward_you": {"reaction": "hostile"},
                "from_you": {"reaction": "hostile"}}
        with patch.object(area_knockback.reactions, "Reactions") as reactions, patch.object(self.world.casts, "run") as cast:
            reactions.return_value.describe.return_value = view
            typhoon = area_knockback._run(self.world, "typhoon", True, 3, None)
            storm = area_knockback._run(self.world, "thunderstorm", True, 3, None)
        self.assertEqual([row["guid"] for row in typhoon["visible_candidates"]], ["2", "4"])
        self.assertEqual([row["guid"] for row in storm["visible_candidates"]], ["2", "3", "5"])
        cast.assert_not_called()

    @patch.object(area_knockback, "_preview_targets", return_value=[{"guid": "2"}])
    def test_typhoon_matches_fresh_caster_aura_and_outward_jump(self, _):
        def aura(caster):
            return {"caster_guid": str(caster), "spell_id": 61391, "remaining_ms": 6000}

        def cast(*args, **kwargs):
            now = time.monotonic()
            self.play.combat.auras = {
                2: {0: (now, aura(1))},
                3: {0: (now - 100, aura(1)), 1: (now, aura(9))},
            }
            jump = _MvSpline(90, [(6, 0, 0), (12, 0, 0)], 500, SPLINEFLAG_PARABOLIC)
            self.unit.last_parabolic_spline = jump
            self.unit.spline = _MvSpline(99, [(12, 0, 0), (10, 0, 0)], 500)
            return {"status": "executed", "hits": [], "misses": []}

        self.world.casts.run.side_effect = cast
        result = area_knockback._run(self.world, "typhoon", False, 3, None)
        self.assertEqual(result["target_evidence"], "caster_aura")
        self.assertEqual(result["landed_count"], 1)
        self.assertEqual([(row["guid"], row["status"]) for row in result["targets"]], [("2", "landed")])
        self.assertEqual(result["targets"][0]["movement"]["position"], (12, 0, 0))

    def test_thunderstorm_hit_is_not_proof_of_displacement(self):
        stored = _MvSpline(90, [(6, 0, 0), (12, 0, 0)], 500, SPLINEFLAG_PARABOLIC)
        self.unit.last_parabolic_spline = stored
        with patch.object(self.world.casts, "run",
                          return_value={"status": "executed", "hits": ["1", "2"], "misses": []}):
            result = area_knockback._run(self.world, "thunderstorm", False, 3, None)
        self.assertEqual(result["landed_count"], 0)
        self.assertEqual(result["targets"], [{"guid": "2", "entry": 94, "status": "movement_unconfirmed"}])

    def test_thunderstorm_glyph_marks_hit_with_no_push(self):
        self.play.talent_layout = talents.TalentLayout(0, (talents.TalentGroup(262, (), (612,)),))
        self.world.casts.run.return_value = {"status": "executed", "hits": ["2"], "misses": []}
        result = area_knockback._run(self.world, "thunderstorm", False, 3, None)
        self.assertEqual(result["targets"][0]["status"], "glyph_suppressed")
        self.play._wait.assert_not_called()
