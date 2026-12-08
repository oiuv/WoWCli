import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import run_verb
from wowcli.gameplay.casting import CastConfirmation


ITEM_GUID = 4611686018444644096


class ItemUseTests(unittest.TestCase):
    def build_world(self):
        player = SimpleNamespace(objs={}, inventory=Mock(return_value=[(255, 28, ITEM_GUID, 117, 3)]),
                                 item_count=Mock(return_value=3))
        world = SimpleNamespace(play=player, casts=CastConfirmation(), char_guid=71,
                                inventory_failure=(23, (0, 0)), use_item=Mock(), pump=Mock(), emit=Mock(),
                                client_catalog=SimpleNamespace(lookup=lambda *_: {"name": "Tough Jerky"}))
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
