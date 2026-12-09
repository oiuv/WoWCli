import unittest
from types import SimpleNamespace

from wowcli.cli import PlayState
from wowcli.gameplay import movement_root


class MovementRootTests(unittest.TestCase):
    def test_only_updates_the_current_mover(self):
        world = SimpleNamespace(_mguid=lambda: 0x0700000000001122)
        play = PlayState(world)

        # The root mask and byte order differ from the unroot layout.
        other_root = bytes.fromhex("9106220000000077")
        own_root = bytes.fromhex("9106100000000023")
        other_unroot = bytes.fromhex("3877060000000022")
        own_unroot = bytes.fromhex("3823060000000010")

        play._on_packet(movement_root.ROOT, other_root)
        self.assertFalse(play.rooted)
        play._on_packet(movement_root.ROOT, own_root)
        self.assertTrue(play.rooted)
        play._on_packet(movement_root.UNROOT, other_unroot)
        self.assertTrue(play.rooted)
        play._on_packet(movement_root.UNROOT, own_unroot)
        self.assertFalse(play.rooted)
