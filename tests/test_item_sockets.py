from types import SimpleNamespace
import json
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

    def preview_fixture(self, existing=False):
        start = UF_ITEM_ENCHANTMENT
        fields = {start + 3 * 2: 4643, start + 3 * 3: 4650, start + 3 * 5: 4848} if existing else {}
        robe = SimpleNamespace(entry=86180, u32=lambda field: fields.get(field, 0))
        player = SimpleNamespace(u64=lambda field: TARGET if field == 108 else 0)
        carried = [(255, 23, RED, 76692, 2), (255, 24, YELLOW, 76700, 1)]
        play = SimpleNamespace(me=lambda: player, objs={TARGET: robe}, is_dead=lambda: False, inventory=lambda: carried)
        catalog = SimpleNamespace(gem_properties=lambda i: {2207: (4643, 2), 2214: (4650, 4)}.get(i),
                                  socket_enchantment=lambda i, _: {4643: (76692, "Red"), 4650: (76700, "Yellow"),
                                                                    4848: (0, "Bonus")}.get(i),
                                  socket_gem_color=lambda i: {4643: 2, 4650: 4}.get(i),
                                  lookup=lambda *a: None)
        self.world = SimpleNamespace(play=play, client_catalog=catalog, emit=Mock(), send_packet=Mock())
        templates = item_templates.ItemTemplates()
        templates.records = {
            86180: item_templates.ItemTemplate("Robe", (2, 4, 0), 4848, 0),
            76692: item_templates.ItemTemplate("Red Gem", (0, 0, 0), 0, 2207),
            76700: item_templates.ItemTemplate("Yellow Gem", (0, 0, 0), 0, 2214),
        }
        self.feature = sockets.ItemSockets(templates)
        return fields

    def preview(self, *args):
        self.feature.execute(self.world, BitWriter, 100, UF_ITEM_ENCHANTMENT, "socket-gems", ["chest", *args])
        self.world.send_packet.assert_not_called()
        self.assertIsNone(self.feature.pending_guid)
        self.assertEqual(self.world.emit.call_args.args, ("item_socket_result",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_preview_tracks_bonus_and_leaves_the_item_and_stacks_untouched(self):
        fields = self.preview_fixture()
        response = self.preview(f"1={RED}", f"2={YELLOW}", "preview=1")
        self.assertEqual(response["status"], "preview")
        self.assertFalse(response["socket_bonus"]["active"])
        projection = response["projection"]
        self.assertTrue(projection["socket_bonus"]["active"])
        self.assertEqual([r["consume_guid"] for r in projection["sockets"]], [str(RED), str(YELLOW)])
        self.assertFalse(projection["requires_replace"])
        fields[UF_ITEM_ENCHANTMENT + 3 * 6] = 3717
        extra = self.preview(f"1={RED}", f"2={YELLOW}", "preview=1")["projection"]
        self.assertTrue(extra["socket_bonus"]["active"])
        self.assertEqual(extra["sockets"][2]["action"], "empty")
        self.assertFalse(self.preview(f"1={RED}", "preview=1")["projection"]["socket_bonus"]["active"])

    def test_preview_marks_replacement_keeps_other_color_and_requires_actual_confirmation(self):
        self.preview_fixture(existing=True)
        response = self.preview(f"2={RED}", "preview=1")
        self.assertTrue(response["socket_bonus"]["active"])
        projection = response["projection"]
        self.assertEqual(projection["replaced_sockets"], [2])
        self.assertEqual([r["action"] for r in projection["sockets"]], ["keep", "replace"])
        self.assertFalse(projection["socket_bonus"]["active"])
        self.assertFalse(projection["sockets"][1]["matches"])
        with self.assertRaisesRegex(ValueError, "occupied"):
            self.preview(f"2={RED}")
        self.world.send_packet.assert_not_called()
        self.world.client_catalog.gem_properties = Mock(side_effect=FileNotFoundError())
        unknown = self.preview(f"2={YELLOW}", "replace=1", "preview=1")["projection"]
        self.assertIsNone(unknown["socket_bonus"]["active"])
        self.assertIsNone(unknown["sockets"][1]["matches"])

    def test_rejects_ambiguous_preview_arguments_and_special_gems(self):
        self.preview_fixture()
        self.world.client_catalog.gem_properties = lambda _: (42, 1)
        for args in (("preview=1",), (f"1={RED}", "preview=1", "preview=1"),
                     (f"1={RED}", "preview=yes"), (f"1={RED}", "preview=1")):
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.preview(*args)
        self.world.send_packet.assert_not_called()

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
