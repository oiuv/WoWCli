import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import disengage, talents


class DisengageTests(unittest.TestCase):
    def test_unsafe_arc_withholds_cast_and_matches_glyph_trajectory(self):
        play = Mock(known_spells={781}, talent_layout=talents.TalentLayout(
            0, (talents.TalentGroup(254, (), (358,)),)))
        play.combat.blocking_cooldown.return_value = None
        world = SimpleNamespace(char_guid=7, map_id=0, pos=(5, 6, 30), orientation=math.pi / 2,
                                play=play, casts=Mock(), client_catalog=None)
        with patch.object(disengage.foot_path, "blocked", return_value=None), patch.object(
                disengage, "_plan", return_value=("obstacle", None)) as plan:
            result = disengage._run(world, Mock(), False, 4)
        self.assertEqual(result["status"], "obstacle")
        self.assertTrue(result["glyph_of_disengage"])
        world.casts.run.assert_not_called()
        launch = plan.call_args.args[-1]
        self.assertEqual(launch.vertical, -11)
        self.assertAlmostEqual(launch.sine, -1)

    def test_requires_a_new_matching_realm_launch(self):
        launch = disengage._launch(SimpleNamespace(char_guid=7, orientation=0.0), False)
        match = {"sequence": 2, "direction": (-1, 0), "horizontal_speed": 20, "vertical_speed": -7}
        self.assertTrue(disengage._matching(match, 1, launch))
        self.assertFalse(disengage._matching(match, 2, launch))
        self.assertFalse(disengage._matching(dict(match, direction=(1, 0)), 1, launch))
        self.assertFalse(disengage._matching(dict(match, vertical_speed=-11), 1, launch))
