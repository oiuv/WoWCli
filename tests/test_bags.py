import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli.cli import UF_ITEM_DYNAMIC_FLAGS, UF_ITEM_EXPIRATION, run_verb
from wowcli.gameplay import bags


class BagMoveTests(unittest.TestCase):
    def test_distinguishes_moving_swapping_and_partial_merging(self):
        one = bags.Stack(11, 159, 5)
        other = bags.Stack(12, 117, 1)
        water = bags.Stack(13, 159, 18)
        cases = [
            ((one, None, None, one), {"operation": "move", "moved_count": 5}),
            ((one, other, other, one), {"operation": "swap", "moved_count": 5}),
            ((one, water, one._replace(count=3), water._replace(count=20)),
             {"operation": "merge", "moved_count": 2}),
            ((one, water, one, water), None),
        ]
        for inputs, answer in cases:
            with self.subTest(inputs=inputs):
                self.assertEqual(bags._observe_move(*inputs), answer)

    def test_split_confirms_overflow_in_additional_inventory_position(self):
        rows = [(255, 32, 11, 159, 5), (255, 33, 12, 159, 19)]

        def wait(predicate, timeout):
            rows[0] = (255, 32, 11, 159, 3)
            self.assertFalse(predicate())
            rows[1] = (255, 33, 12, 159, 20)
            rows.append((255, 34, 13, 159, 1))
            return predicate()

        world = SimpleNamespace(
            play=SimpleNamespace(me=lambda: object(), inventory=lambda: rows,
                                 carried_slot_range=lambda _: range(23, 39), _wait=wait),
            send_packet=Mock(), emit=Mock(), client_catalog=SimpleNamespace(lookup=lambda *_: None),
        )
        bags.execute(world, "item-split", ["255", "32", "255", "33", "2"])
        world.send_packet.assert_called_once_with(0x02EC, bytes.fromhex("ff 02 00 00 00 ff 20 21"))
        data = json.loads(world.emit.call_args.kwargs["data"])
        self.assertEqual(data["status"], "moved")
        self.assertEqual(data["operation"], "split")
        self.assertEqual(data["destinations"], [
            {"bag": 255, "slot": 33, "added_count": 1},
            {"bag": 255, "slot": 34, "added_count": 1},
        ])

    def test_inventory_move_excludes_bank_slots(self):
        world = SimpleNamespace(play=SimpleNamespace(me=lambda: object(), carried_slot_range=lambda _: range(23, 39)),
                                send_packet=Mock())
        with self.assertRaisesRegex(ValueError, "outside the carried inventory"):
            bags.execute(world, "item-move", ["255", "32", "255", "39"])
        world.send_packet.assert_not_called()


class BagStackTests(unittest.TestCase):
    def test_preview_and_confirmation_use_current_stacks_and_stop_on_missing_receipt(self):
        rows = [(255, 32, 101, 2447, 12), (255, 33, 102, 2447, 9), (19, 2, 103, 2447, 5),
                (255, 35, 104, 2447, 4), (255, 36, 105, 2447, 3), (255, 37, 106, 2447, 2)]
        fields = {104: {UF_ITEM_EXPIRATION: 40}, 105: {UF_ITEM_DYNAMIC_FLAGS: 1},
                  106: {UF_ITEM_DYNAMIC_FLAGS: 8}}
        objects = {guid: SimpleNamespace(u32=lambda field, guid=guid: fields.get(guid, {}).get(field, 0))
                   for _, _, guid, _, _ in rows}
        world = SimpleNamespace(
            play=SimpleNamespace(me=lambda: object(), inventory=lambda: rows, objs=objects),
            item_templates=SimpleNamespace(fetch=Mock(), records={2447: SimpleNamespace(name="Peacebloom", stack_size=20)}),
            send_packet=Mock(), emit=Mock(),
        )

        def command(line):
            run_verb(world, None, line, strict=True)
            self.assertEqual(world.emit.call_args.args[0], "item_stack")
            return json.loads(world.emit.call_args.kwargs["data"])

        preview = command("item-stack 2447")
        self.assertEqual(preview["status"], "preview")
        self.assertEqual(preview["planned_freed_slots"], 1)
        self.assertEqual([(step["source"]["guid"], step["count"]) for step in preview["moves"]],
                         [("103", 5), ("102", 3)])
        self.assertEqual({row["guid"]: row["reason"] for row in preview["skipped"]},
                         {"104": "expiring", "106": "special_flags"})
        world.send_packet.assert_not_called()

        def wait(predicate, _):
            self.assertFalse(predicate())
            if world.send_packet.call_count == 1:
                rows[0] = (255, 32, 101, 2447, 17)
                rows.pop(2)
                self.assertTrue(predicate())

        world.play._wait = wait
        result = command("item-stack 2447 confirm=1")
        self.assertEqual(result["status"], "unconfirmed")
        self.assertEqual((result["freed_slots"], result["moved_count"]), (1, 5))
        self.assertEqual([step["status"] for step in result["moves"]], ["merged", "unconfirmed"])
        self.assertEqual([call.args for call in world.send_packet.call_args_list], [
            (0x035D, bytes.fromhex("02 13 ff 20 bc")),
            (0x035D, bytes.fromhex("21 ff ff 20 bc")),
        ])
