import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from wowcli.cli import BitWriter
from wowcli.gameplay import guild_finder, guild_finder_packets as wire


class GuildFinderTests(unittest.TestCase):
    def test_post_packet_field_order_and_utf8_byte_count(self):
        text = "\u5468\u672b".encode("utf-8")
        post = wire.post_packet(BitWriter, 2, 2, 4, 8, True, text)
        self.assertEqual(post, struct.pack("<IIII", 2, 2, 4, 8) + bytes.fromhex("01a0") + text)

    def test_recruits_requires_invite_right_before_requesting_applications(self):
        world = SimpleNamespace(send_packet=Mock(), guild=SimpleNamespace(
            read_permissions=Mock(return_value={"rank_id": 4, "rights": 0x43})))
        with patch.object(guild_finder, "membership", return_value=1):
            result = guild_finder.GuildFinder()._recruits(world, (0,))
        self.assertEqual(result, {"status": "permission_denied"})
        world.send_packet.assert_not_called()
