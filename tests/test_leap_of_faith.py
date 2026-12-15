import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.gameplay import leap_of_faith


CASTER, ALLY, GUEST = 10, 24, 25
ORIGIN, START = (0, 0, 0), (18, 0, 0)


class LeapOfFaithTests(unittest.TestCase):
    def setUp(self):
        play = Mock(known_spells={leap_of_faith.SPELL}, spellbook_seen=True, pending_worldport=None)
        play.me.return_value.combat_reach = 1.5
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.combat.blocking_cooldown.return_value = None
        self.ally = Mock(guid=ALLY, kind="player", spline=None, combat_reach=1.5)
        self.ally.position.return_value = START
        self.ally.alive.return_value = True
        self.guest = Mock(guid=GUEST, kind="player", position=Mock(return_value=(8, 0, 0)))
        play.objs = {ALLY: self.ally, GUEST: self.guest}
        self.world = SimpleNamespace(play=play, char_guid=CASTER, map_id=0, pos=ORIGIN, _mguid=lambda: CASTER,
                                     party=SimpleNamespace(group={"members": [{"guid": str(ALLY), "name": "Ally"}]}),
                                     resolve_target={"Ally": ALLY, "Guest": GUEST}.get,
                                     client_catalog=Mock(), casts=Mock())
        self.world.casts.run.return_value = {"status": "executed", "hits": [str(ALLY)]}

    def test_preview_validates_group_range_without_casting(self):
        preview = leap_of_faith._pull(self.world, "Ally", True, 2)
        self.assertEqual((preview["status"], preview["target_name"]), ("ready", "Ally"))
        self.assertEqual(leap_of_faith._pull(self.world, "Guest", True, 2)["status"], "outside_group")
        self.ally.position.return_value = (100, 0, 0)
        self.assertEqual(leap_of_faith._pull(self.world, "Ally", True, 2)["status"], "out_of_range")
        self.world.casts.run.assert_not_called()

    def test_preview_reports_the_estimated_cooldown(self):
        cooldown = {"estimated": True, "remaining_ms": 90000}
        timer = self.world.play.combat.blocking_cooldown
        timer.side_effect = lambda *_, include_spell_estimates=False, **kwargs: (
            cooldown if include_spell_estimates else None)
        result = leap_of_faith._pull(self.world, "Ally", True, 2)
        self.assertEqual(result["status"], "cooldown")
        self.assertEqual(result["cooldown"], cooldown)
        self.world.casts.run.assert_not_called()

    def test_cast_requires_the_target_to_be_hit(self):
        self.world.casts.run.return_value["hits"] = []
        result = leap_of_faith._pull(self.world, "Ally", False, 2)
        self.assertEqual(result["status"], "target_not_hit")
        self.world.play._wait.assert_not_called()

    def test_cast_and_stale_or_ordinary_movement_do_not_confirm_landing(self):
        old = Mock(flags=leap_of_faith.PARABOLIC, dur=800, pts=[START, ORIGIN])
        self.ally.spline = old
        self.assertEqual(leap_of_faith._pull(self.world, "Ally", False, 2)["status"], "movement_unconfirmed")

        def walk(ready, timeout, step):
            self.ally.spline = Mock(flags=0, dur=1000, pts=[START, ORIGIN])
            self.ally.position.return_value = ORIGIN
            self.assertFalse(ready())

        self.world.play._wait.side_effect = walk
        self.assertEqual(leap_of_faith._pull(self.world, "Ally", False, 2)["status"], "movement_unconfirmed")

    def test_new_server_jump_must_finish_at_its_destination(self):
        destination = (2, 0, 0)
        end = Mock(return_value=101)
        jump = Mock(flags=leap_of_faith.PARABOLIC, dur=800, pts=[START, destination], end_t=end)

        def wait(ready, timeout, step):
            self.assertFalse(ready())
            self.ally.spline = jump
            self.ally.position.return_value = destination
            self.assertFalse(ready())
            end.return_value = 99
            self.assertTrue(ready())

        self.world.play._wait.side_effect = wait
        with patch.object(leap_of_faith.time, "time", return_value=100):
            result = leap_of_faith._pull(self.world, "Ally", False, 2)
        self.assertEqual((result["status"], result["landing"]["position"]), ("landed", destination))
        self.world.casts.run.assert_called_once_with(self.world, leap_of_faith.SPELL, ALLY, 2, check_cooldown=True)
