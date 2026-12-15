import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import PlayState, SMSG_MONSTER_MOVE, SPLINEFLAG_PARABOLIC, TrackedObject, _MvSpline
from wowcli.gameplay import grip


CENTER = (0, 0, 0)
START = (12, 0, 0)


class GripTests(unittest.TestCase):
    def setUp(self):
        self.caster = Mock(guid=1, kind="player", combat_reach=1.5)
        self.caster.alive.return_value = True
        self.unit = Mock(guid=2, kind="unit", entry=90, combat_reach=1.5, last_parabolic_spline=None)
        self.unit.position.return_value = START
        self.unit.alive.return_value = True
        self.unit.attackable.return_value = True
        self.play = Mock(known_spells={grip.DEATH_GRIP, grip.GOREFIENDS_GRASP}, pending_worldport=None)
        self.play.objs = {1: self.caster, 2: self.unit}
        self.play.me.return_value = self.caster
        self.play.is_dead.return_value = False
        self.play.on_taxi.return_value = False
        self.play.combat.blocking_cooldown.return_value = None
        self.world = SimpleNamespace(play=self.play, char_guid=1, map_id=0, pos=CENTER, _mguid=lambda: 1,
                                     resolve_target={"2": 2}.get, client_catalog=Mock(), casts=Mock())

    def test_grasp_preview_accounts_for_reach_without_casting(self):
        self.unit.position.return_value = (21, 0, 0)
        result = grip._result(self.world, grip.GOREFIENDS_GRASP, "self", True, 2)
        self.assertEqual(result["status"], "ready")
        self.assertEqual([row["guid"] for row in result["visible_candidates"]], ["2"])
        self.world.casts.run.assert_not_called()

    def test_death_grip_preview_checks_facing(self):
        with patch.object(grip, "facing_requirements", return_value={"status": "unmet"}):
            result = grip._result(self.world, grip.DEATH_GRIP, "2", True, 2)
        self.assertEqual(result["status"], "wrong_facing")
        self.world.casts.run.assert_not_called()

    def test_grasp_reports_each_native_result(self):
        immune = Mock(guid=3, kind="unit", entry=91, combat_reach=1.5, last_parabolic_spline=None)
        immune.position.return_value = (8, 0, 0)
        self.play.objs[3] = immune
        miss = {"guid": "3", "reason_name": "IMMUNE2"}

        def cast(*args, **kwargs):
            self.unit.last_parabolic_spline = _MvSpline(98, [START, CENTER], 800, SPLINEFLAG_PARABOLIC)
            self.unit.spline = _MvSpline(99, [CENTER, (2, 0, 0)], 500)
            return {"status": "executed", "hits": ["1", "2"], "misses": [miss]}

        self.world.casts.run.side_effect = cast
        with patch.object(grip.time, "time", return_value=100):
            result = grip._result(self.world, grip.GOREFIENDS_GRASP, "self", False, 2)
        self.assertEqual(result["status"], "resolved")
        self.assertEqual(result["landed_count"], 1)
        self.assertEqual({row["guid"]: row["status"] for row in result["targets"]},
                         {"2": "landed", "3": "immune"})
        self.play._wait.assert_not_called()

    def test_hit_and_old_jump_do_not_confirm_new_movement(self):
        self.unit.last_parabolic_spline = _MvSpline(98, [START, CENTER], 800, SPLINEFLAG_PARABOLIC)
        self.unit.spline = _MvSpline(99, [START, CENTER], 800)
        self.world.casts.run.return_value = {"status": "executed", "hits": ["2"], "misses": []}
        result = grip._result(self.world, grip.DEATH_GRIP, "2", False, 2)
        self.assertEqual(result["status"], "movement_unconfirmed")

    def test_native_movement_retains_the_jump_after_chase_update(self):
        unit = TrackedObject(2, 3)
        play = SimpleNamespace(w=SimpleNamespace(char_guid=1), objs={2: unit}, vehicle=False)
        jump = {"guid": 2, "transport": 0, "flags": SPLINEFLAG_PARABOLIC, "seat": None,
                "duration": 700, "pts": [START, CENTER]}
        chase = dict(jump, flags=0, pts=[CENTER, (2, 0, 0)])
        with patch("wowcli.cli.mv_read_monster_move", side_effect=(jump, chase)):
            PlayState._on_packet(play, SMSG_MONSTER_MOVE, b"")
            original = unit.spline
            PlayState._on_packet(play, SMSG_MONSTER_MOVE, b"")
        self.assertIs(unit.last_parabolic_spline, original)
        self.assertIsNot(unit.spline, original)
