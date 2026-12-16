import math
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import _MvSpline
from wowcli.gameplay import distract


class DistractTests(unittest.TestCase):
    def test_only_fresh_in_place_turns_toward_the_lure_confirm_a_hit(self):
        start = (12, 0, 0)
        center = (12, 6, 0)
        previous = _MvSpline(100, [start, start], 0, facing=math.pi / 2)
        turns_away = Mock(guid=3, kind="unit", entry=94, o=math.pi / 2, spline=None, unit_flags=0)
        stale = Mock(guid=4, kind="unit", entry=94, o=math.pi / 2, spline=previous, unit_flags=0)
        turns = Mock(guid=2, kind="unit", entry=94, o=math.pi, spline=None, unit_flags=0)
        units = (turns, turns_away, stale)
        for unit in units:
            unit.position.return_value = start
        play = Mock(pending_worldport=None, known_spells={1725}, objs={unit.guid: unit for unit in units})
        play.is_dead.return_value = play.on_taxi.return_value = False
        play.combat.auras = {}
        play.combat.complete_auras = {1}
        world = SimpleNamespace(play=play, char_guid=1, map_id=0, pos=(0, 0, 0), _mguid=lambda: 1,
                                casts=Mock())

        def cast(*args, **kwargs):
            turns.spline = _MvSpline(101, [start, start], 0, facing=math.pi / 2)
            turns_away.spline = _MvSpline(101, [start, start], 0, facing=0.0)
            return {"status": "executed", "hits": ["2", "3", "4"], "misses": []}

        world.casts.run.side_effect = cast
        result = distract._run(world, center, False, 1, None, 0x80000)
        world.casts.run.assert_called_once_with(world, 1725, None, 1, destination=center, check_cooldown=True)
        self.assertEqual(result["turned_count"], 1)
        self.assertEqual([(row["guid"], row["status"]) for row in result["targets"]],
                         [("2", "turned"), ("3", "turn_unconfirmed"), ("4", "turn_unconfirmed")])
