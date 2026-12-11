from types import SimpleNamespace
import unittest

from wowcli.gameplay import pvp_sewers


class SewersWaterfallTest(unittest.TestCase):
    def test_warning_does_not_imply_collision(self):
        def snapshot(gate, visual, collision):
            states = {192642: gate, 191877: visual, 194395: collision}
            objects = {entry: SimpleNamespace(kind="go", entry=entry, u32=lambda *args, state=state: state)
                       for entry, state in states.items() if state is not None}
            world = SimpleNamespace(play=SimpleNamespace(objs=objects))
            result = pvp_sewers.describe(world, 0)
            return result["phase"], result["blocks_movement"]

        self.assertEqual(snapshot(1, 1, 1), ("waiting_for_start", None))
        self.assertEqual(snapshot(0, 0, 0), ("clear", False))
        self.assertEqual(snapshot(0, 1, 0), ("warning", False))
        self.assertEqual(snapshot(0, 1, 1), ("active", True))
        self.assertEqual(snapshot(0, 1, None), ("awaiting_objects", None))
