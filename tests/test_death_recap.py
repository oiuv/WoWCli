import json
import unittest
from unittest.mock import Mock, patch

from wowcli import cli


class DeathRecapTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.char_guid = cli.player_guid(3)
        self.world.map_id, self.world.pos = 0, (1.0, 2.0, 3.0)
        self.world.emit = Mock()
        player = cli.TrackedObject(self.world.char_guid, 4)
        self.world.play.objs[player.guid] = player
        clock = patch("wowcli.gameplay.death_recap.time.monotonic", return_value=100)
        self.clock = clock.start()
        self.addCleanup(clock.stop)
        self.player = player
        self.world.play._merge(player, {cli.UF_UNIT_MAX_HEALTH: 100, cli.UF_UNIT_HEALTH: 100}, created=True)

    def record(self, at, source=42, target=None, amount=20, overkill=0, absorbed=0):
        self.clock.return_value = at
        self.world.combat_log.record(self.world, source, self.player.guid if target is None else target,
                                     {"type": "damage", "amount": amount, "overkill": overkill,
                                      "absorbed": absorbed,
                                      "effective_amount": amount - overkill if overkill is not None else None})

    def health(self, at, health):
        self.clock.return_value = at
        self.world.play._merge(self.player, {cli.UF_UNIT_HEALTH: health})

    def recap(self, args=""):
        cli.run_verb(self.world, None, ("death-recap " + args).strip(), strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_late_fatal_hit_and_personal_window_remain_after_resurrection(self):
        self.record(101, amount=15)
        self.record(112, target=40, amount=900, overkill=200)
        self.record(117, amount=40, absorbed=12)
        self.health(118, 60)
        self.health(119, 0)
        self.record(119.2, amount=81, overkill=21)
        self.record(121, amount=99, overkill=99)
        self.health(123, 50)
        self.record(125, amount=5)

        view = self.recap("seconds=8 limit=1")
        self.assertEqual(view["position"], [1, 2, 3])
        self.assertEqual(view["last_observed_health"], 60)
        self.assertEqual(view["event_count"], 2)
        self.assertEqual(view["totals"], {"reported_damage": 121, "effective_damage": 100,
                                         "absorbed_damage": 12, "effective_healing": 0})
        self.assertEqual(len(view["events"]), 1)
        self.assertEqual(view["fatal_event"]["overkill"], 21)
        self.assertGreater(view["fatal_event"]["offset_ms"], 0)

    def test_map_and_life_boundaries_exclude_older_damage_and_no_cause_is_inferred(self):
        self.record(104, amount=91, overkill=30)
        self.world.map_id = 1
        self.record(105, source=None, amount=70, overkill=None)
        self.health(106, 0)
        view = self.recap()
        self.assertEqual(view["map_id"], 1)
        self.assertEqual(view["event_count"], 1)
        self.assertIsNone(view["fatal_event"])
        self.assertIsNone(view["totals"]["effective_damage"])
        self.assertEqual(view["last_damage_event"]["amount"], 70)

        self.health(107, 50)
        self.record(109, amount=50)
        self.health(109.3, 0)
        again = self.recap("limit=0")
        self.assertEqual(again["event_count"], 1)
        self.assertEqual(again["events"], [])
        self.assertEqual(again["last_damage_event"]["amount"], 50)
