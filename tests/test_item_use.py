import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import ByteReader, run_verb
from wowcli.gameplay.casting import CastConfirmation
from wowcli.gameplay.combat_state import CombatState


ITEM_GUID = 4611686018444644096


class ItemUseTests(unittest.TestCase):
    def build_world(self):
        player = SimpleNamespace(objs={}, inventory=Mock(return_value=[(255, 28, ITEM_GUID, 117, 3)]),
                                 item_count=Mock(return_value=3), combat=CombatState())
        world = SimpleNamespace(play=player, casts=CastConfirmation(), char_guid=71,
                                inventory_failure=(23, (0, 0)), use_item=Mock(), pump=Mock(), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: {"name": "Tough Jerky"},
                                                               item_use_cooldown=lambda *_: None))
        return world

    def test_item_match_uses_its_own_source_guid_and_sequence(self):
        world = self.build_world()

        def wait(predicate, _timeout):
            self.assertIsNone(world.inventory_failure)
            reply = {"spell_id": 433, "cast_sequence": 2, "caster_guid": "71", "cast_source_guid": "71"}
            with patch("wowcli.gameplay.casting.decode_spell_go", return_value=reply):
                world.casts.receive_success(world.char_guid, None)
                self.assertFalse(predicate())
                reply.update(cast_source_guid=str(ITEM_GUID), cast_sequence=3)
                world.casts.receive_success(world.char_guid, None)
                self.assertFalse(predicate())
                reply.update(cast_sequence=2)
                world.casts.receive_success(world.char_guid, None)
                self.assertTrue(predicate())
            world.play.item_count.return_value = 2

        world.play._wait = wait
        run_verb(world, None, "use-item-confirm 255 28", strict=True)
        world.use_item.assert_called_once_with(255, 28, ITEM_GUID, sequence=2)
        world.pump.assert_called_once_with(0.5)
        self.assertIsNone(world.casts.pending)
        self.assertIsNone(world.casts.item_guid)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(world.emit.call_args.args, ("item_use_result",))
        self.assertEqual((result["status"], result["spell_id"], result["consumed"], result["remaining_in_bags"]),
                         ("executed", 433, 1, 2))

    def test_ground_use_preserves_request_and_matches_the_item_cast(self):
        world = self.build_world()
        world.play.use_item_target = Mock()

        def wait(predicate, timeout):
            self.assertEqual(timeout, 6)
            reply = {"spell_id": 42628, "cast_sequence": 2, "caster_guid": "71", "cast_source_guid": str(ITEM_GUID)}
            world.casts.match_success(world.char_guid, reply)
            self.assertTrue(predicate())

        world.play._wait = wait
        run_verb(world, None, "use-item-confirm 255 28 at=1603.47,-2270.64,13.07 timeout=6", strict=True)
        world.use_item.assert_not_called()
        world.play.use_item_target.assert_called_once_with(
            255, 28, ITEM_GUID, target_guid=None, dest=(1603.47, -2270.64, 13.07), sequence=2)
        data = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(data["requested_destination"], [1603.47, -2270.64, 13.07])
        self.assertEqual((data["status"], data["consumed"], data["cast_sequence"]), ("executed", 0, 2))

    def test_invalid_ground_use_fails_before_dispatch(self):
        world = self.build_world()
        world.play.use_item_target = Mock()
        for at in ("1,2", "1,2,3,4", "1,nan,3", "inf,1,1", "1,2,1e100", "a,2,3"):
            with self.subTest(at=at), self.assertRaises(ValueError):
                run_verb(world, None, f"use-item-confirm 255 28 at={at}", strict=True)
        world.use_item.assert_not_called()
        world.play.use_item_target.assert_not_called()

    def test_item_reports_matched_rejection_without_a_stack_change(self):
        world = self.build_world()

        def wait(predicate, _timeout):
            world.inventory_failure = (23, (ITEM_GUID + 1, 0))
            world.casts.receive_failure(struct.pack("<IIB", 433, 70, 1))
            self.assertFalse(predicate())
            world.casts.receive_failure(struct.pack("<IIB", 433, 70, 2))
            self.assertTrue(predicate())

        world.play._wait = wait
        run_verb(world, None, "use-item-confirm 255 28 timeout=1", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["reason"], result["consumed"]), ("rejected", 70, 0))
        world.pump.assert_not_called()

    def test_history_blocks_an_item_without_sending_a_cast(self):
        world = self.build_world()
        packed = b"\x00\x00\x20" + struct.pack("<5I", 30000, 117, 30000, 11, 433)
        world.play.combat.receive_history(world.char_guid, ByteReader(packed))
        run_verb(world, None, "use-item-confirm 255 28", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["cast_sequence"], result["consumed"]), ("cooldown", None, 0))
        self.assertGreater(result["cooldown"]["remaining_ms"], 27000)
        world.use_item.assert_not_called()

    def test_estimate_explains_timeout_without_blocking_the_request(self):
        world = self.build_world()
        world.client_catalog.item_use_cooldown = lambda *_: (11, 10_000, 10_000)
        world.play.combat.observe_item_cast(world.char_guid, 117, 433, world.client_catalog)
        world.play._wait = lambda predicate, _: predicate()
        run_verb(world, None, "use-item-confirm 255 28", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["estimated_cooldown"]["spell_id"]), ("timed_out", 433))
        world.use_item.assert_called_once_with(255, 28, ITEM_GUID, sequence=2)

    def test_consumption_alone_is_distinct_from_confirmed_spell_execution(self):
        world = self.build_world()

        def wait(predicate, _timeout):
            self.assertFalse(predicate())
            world.play.item_count.return_value = 2
            self.assertFalse(predicate())

        world.play._wait = wait
        run_verb(world, None, "use-item-confirm 255 28", strict=True)
        result = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual((result["status"], result["consumed"]), ("consumed", 1))
        self.assertNotIn("spell_id", result)

    def test_ground_item_uses_the_observed_guid_in_both_coordinate_formats(self):
        for coordinates in ("10 20 30", "10,20,30"):
            with self.subTest(coordinates=coordinates):
                world = self.build_world()
                run_verb(world, None, f"use-item-at 255 28 {coordinates}", strict=True)
                world.use_item.assert_called_once_with(255, 28, ITEM_GUID, dest=(10.0, 20.0, 30.0))
