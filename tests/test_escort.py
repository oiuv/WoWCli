import json
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.gameplay import escort


def unit(guid, position, *, alive=True):
    return SimpleNamespace(guid=guid, entry=17312, kind="unit", position=lambda: position,
                           alive=lambda: alive, health=100 if alive else 0, max_health=100)


class EscortTests(unittest.TestCase):
    def setUp(self):
        self.magwin = unit(71, (20, 0, 0))
        play = SimpleNamespace(objs={71: self.magwin}, last_seen={}, quest_status=Mock(return_value="incomplete"),
                               is_dead=lambda: False, fight_nearby=Mock(return_value=False), walk_to=Mock())
        self.world = SimpleNamespace(play=play, map_id=530, pos=(0, 0, 0), pump=Mock(),
                                     emit=Mock(), quest_discovery=SimpleNamespace(creatures={17312: {"name": "Magwin"}}))
        self.escort = escort.Escort(self.world, self.magwin, 9528)

    def test_same_entry_replacement_does_not_replace_the_tracked_guid(self):
        self.assertEqual(self.escort.snapshot(self.world)["distance_yards"], 20)
        self.world.play.objs = {72: unit(72, (1, 0, 0))}
        row = self.escort.observe(self.world)
        self.assertEqual((row["guid"], row["target_status"]), ("71", "out_of_view"))
        self.assertEqual(row["last_seen"], {"map": 530, "position": (20, 0, 0)})
        self.world.play.objs[71] = unit(71, (4, 0, 0))
        self.assertEqual(self.escort.snapshot(self.world)["distance_yards"], 4)

    def test_death_and_quest_failure_remain_distinct(self):
        self.world.play.objs[71] = unit(71, (20, 0, 0), alive=False)
        row = self.escort.observe(self.world)
        self.assertEqual((row["target_status"], row["quest_status"]), ("dead", "incomplete"))
        self.assertEqual(self.escort.outcome(self.world, float("inf")), "target_dead")
        self.world.play.quest_status.return_value = "failed"
        self.assertEqual(self.escort.outcome(self.world, float("inf")), "quest_failed")

    def test_follow_stops_when_realm_completes_the_quest(self):
        def walk(goal, range_, verb, args, **options):
            self.assertEqual(goal(), (20, 0, 0))
            self.assertFalse(options["abort_fn"]())
            self.world.pos = (17, 0, 0)
            self.world.play.quest_status.return_value = "complete"
            self.assertTrue(options["abort_fn"]())

        self.world.play.walk_to.side_effect = walk
        self.escort.follow(self.world, distance=7, timeout=1, lost=1, fight=True)
        result = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["movement_legs"]), ("completed", 1))
        self.assertEqual(self.world.play.fight_nearby.call_args.kwargs["protect"], 71)
