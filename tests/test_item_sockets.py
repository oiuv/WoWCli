from types import SimpleNamespace
import struct
import unittest
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, UF_ITEM_ENCHANTMENT
from wowcli.gameplay import item_sockets as sockets
from wowcli.gameplay import item_templates


TARGET = 0x4000004500230001
RED = 0x400000B2000000A1
YELLOW = 0x40000000C400A300


class ItemSocketTests(unittest.TestCase):
    def test_socket_packet_interleaves_sparse_item_and_gem_guids(self):
        raw = sockets.encode_request(BitWriter, TARGET, (RED, 0, YELLOW))
        self.assertEqual(raw, bytes.fromhex("900348564122b3c5a0a241414400"))
        result = sockets.decode_result(ByteReader(bytes.fromhex(
            "a922f0120000414423120000000000002a12000000"
        )))
        self.assertEqual(result, sockets.SocketResult(TARGET, 4848, (4643, 0, 4650)))

    def test_hotfix_socket_fields_follow_length_prefixed_localized_strings(self):
        name = "测试护甲".encode()
        record = (struct.pack("<I", 86180) + bytes(99 * 4) + struct.pack("<H", len(name)) + name + b"\0"
                  + bytes(6) + b"\x03\x00abc\0" + bytes(14 * 4)
                  + struct.pack("<8I", 2, 4, 0, 0, 0, 0, 4848, 0) + bytes(7 * 4))
        header = struct.pack("<4I", 86180, 0, item_templates.ITEM_SPARSE_HASH, len(record))
        self.assertEqual(item_templates.decode_template(ByteReader(header + record)),
                         (86180, item_templates.ItemTemplate("测试护甲", (2, 4, 0), 4848, 0, description="abc")))

    def test_confirmation_requires_matching_socket_reply_and_stack_consumption(self):
        carried = [(255, 23, RED, 76692, 2), (255, 24, YELLOW, 76700, 1)]
        target = TARGET, SimpleNamespace(entry=86180, u32=lambda _: 0), 1
        world = SimpleNamespace(
            play=SimpleNamespace(inventory=lambda: carried),
            send_packet=Mock(),
            client_catalog=SimpleNamespace(
                gem_properties=Mock(side_effect=FileNotFoundError),
                socket_enchantment=Mock(side_effect=FileNotFoundError),
            ),
        )
        templates = item_templates.ItemTemplates()
        feature = sockets.ItemSockets(templates)
        templates.records = {
            86180: item_templates.ItemTemplate("Robe", (2, 4, 0), 4848, 0),
            76692: item_templates.ItemTemplate("Red Gem", (0, 0, 0), 0, 2207),
            76700: item_templates.ItemTemplate("Yellow Gem", (0, 0, 0), 0, 2214),
        }

        def wait(confirm, timeout):
            feature.receive_result(ByteReader(bytes.fromhex("0012000000231200002a12000000000000")))
            self.assertFalse(confirm())
            feature.result = sockets.SocketResult(TARGET, 4848, (4643, 4650, 0))
            self.assertFalse(confirm())
            carried[:] = [(255, 23, RED, 76692, 1)]
            self.assertTrue(confirm())

        world.play._wait = wait
        result = feature.socket(world, BitWriter, UF_ITEM_ENCHANTMENT, target, {1: RED, 2: YELLOW}, False)
        self.assertEqual(result["status"], "socketed")
        self.assertEqual([row["enchantment_id"] for row in result["sockets"]], [4643, 4650])
        self.assertTrue(result["socket_bonus"]["active"])
        self.assertIsNone(feature.pending_guid)
        world.send_packet.assert_called_once()

    def test_extra_enchantment_exposes_one_prismatic_socket(self):
        value = UF_ITEM_ENCHANTMENT + sockets.EXTRA_SOCKET_ENCHANTMENT * 3
        item = SimpleNamespace(u32=lambda field: 3717 if field == value else 0)
        template = item_templates.ItemTemplate("Belt", (2, 0, 0), 4848, 0)
        self.assertEqual(sockets.available_colors(item, UF_ITEM_ENCHANTMENT, template), [2, 14, 0])
