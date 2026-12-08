import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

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
