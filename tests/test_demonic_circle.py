import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import demonic_circle as circle


PLAYER = 10
OWNER_FIELD = 12


def object_at(guid, owner, x):
    return Mock(guid=guid, u64=Mock(return_value=owner), position=Mock(return_value=(x, 0, 0)))


class DemonicCircleTests(unittest.TestCase):
    def setUp(self):
        play = Mock(char_class=circle.WARLOCK, known_spells={48018, 48020},
                    pending_worldport=None, teleport_arrival=None)
        play.is_dead.return_value = False
        play.on_taxi.return_value = False
        play.combat.snapshot.return_value = {"auras": [{"spell_id": 62388, "remaining_ms": None}],
                                             "aura_baseline_received": True}
        play.combat.blocking_cooldown.return_value = None
        self.world = SimpleNamespace(play=play, char_guid=PLAYER, map_id=0, pos=(10, 0, 0),
                                     on_transport=False, client_catalog=Mock(), casts=Mock(),
                                     _mguid=lambda: PLAYER, emit=Mock())
        self.world.play.objects_of.return_value = []

    def test_foreign_circle_and_out_of_range_own_circle_do_not_send(self):
        world = self.world
        world.play.objects_of.return_value = [object_at(30, 20, 12)]
        with patch.object(circle, "spell_override", return_value=None):
            foreign = circle._move(world, "teleport", OWNER_FIELD, False, 2)
            world.play.objects_of.return_value.append(object_at(31, PLAYER, 55))
            distant = circle._move(world, "teleport", OWNER_FIELD, False, 2)
        self.assertEqual(foreign["status"], "no_visible_circle")
        self.assertEqual(distant["status"], "out_of_range")
        self.assertEqual(distant["circle"]["guid"], "31")
        world.casts.run.assert_not_called()

    def test_placement_requires_a_new_owned_object(self):
        world = self.world
        world.play.objects_of.return_value = [object_at(31, PLAYER, 55)]
        world.casts.run.return_value = {"status": "executed", "spell_id": 48018}

        def wait_for_new(ready, timeout):
            self.assertFalse(ready())
            world.play.objects_of.return_value = [object_at(32, PLAYER, 10)]
            self.assertTrue(ready())

        world.play._wait.side_effect = wait_for_new
        with patch.object(circle, "spell_override", return_value=None):
            result = circle._move(world, "place", OWNER_FIELD, False, 2)
        self.assertEqual(result["status"], "placed")
        self.assertEqual(result["circle"]["guid"], "32")

    def test_teleport_only_confirms_a_fresh_same_map_landing_at_own_circle(self):
        world = self.world
        own = object_at(31, PLAYER, 20)
        world.play.objects_of.return_value = [own]
        world.casts.run.return_value = {"status": "executed", "spell_id": 48020}
        world.play.teleport_arrival = {"map_id": 0, "position": (20, 0, 0), "kind": "same_map"}

        with patch.object(circle, "spell_override", return_value=None):
            stale = circle._move(world, "teleport", OWNER_FIELD, False, 2)
        self.assertEqual(stale["status"], "arrival_unconfirmed")

        def wait_for_new(ready, timeout):
            self.assertFalse(ready())
            world.play.teleport_arrival = dict(world.play.teleport_arrival)
            self.assertTrue(ready())

        world.play._wait.side_effect = wait_for_new
        with patch.object(circle, "spell_override", return_value=None):
            result = circle._move(world, "teleport", OWNER_FIELD, False, 2)
        self.assertEqual(result["status"], "arrived")
        self.assertEqual(result["arrival"]["position"], (20, 0, 0))

    def test_preview_dispatch_does_not_send_when_the_realm_has_not_enabled_teleport(self):
        world = self.world
        world.play.objects_of.return_value = [object_at(31, PLAYER, 20)]
        world.play.combat.snapshot.return_value = {"auras": [], "aura_baseline_received": True}
        with patch.object(circle, "spell_override", return_value=None):
            cli.run_verb(world, SimpleNamespace(), "demonic-circle teleport preview=1", strict=True)
        world.casts.run.assert_not_called()
        self.assertIn("waiting_for_range_aura", world.emit.call_args.kwargs["data"])
