import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import inventory
from wowcli.packet import ByteReader


class ItemTimerTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        self.world.emit = Mock()
        self.world.client_catalog.lookup = Mock(return_value=None)
        self.world.char_guid = 5
        me = cli.TrackedObject(5, 4)
        self.world.play.objs[5] = me
        me.fields[cli.UF_PLAYER_INV_SLOTS + 2 * 15] = 11
        self.items = [(255, 23, 12, 38340, 1), (255, 24, 13, 38340, 1), (255, 25, 14, 111, 1)]
        self.world.play.inventory = lambda: self.items
        for guid, seconds in ((11, 120), (12, 26), (13, 4), (14, 0)):
            obj = cli.TrackedObject(guid, 1)
            obj.fields[cli.UF_ITEM_EXPIRATION] = seconds
            self.world.play.objs[guid] = obj

    def snapshot(self, args=""):
        cli.run_verb(self.world, None, "inventory-state " + args, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("inventory_state",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_filter_preserves_space_and_tracks_duplicate_entries_by_guid(self):
        full = self.snapshot()
        self.assertNotIn("expiration_seconds", full["bags"][-1])
        result = self.snapshot("expiring")
        self.assertEqual([row["guid"] for row in result["bags"]], ["13", "12"])
        self.assertEqual(result["equipped"][0]["expiration_seconds"], 120)
        self.assertEqual(result["bag_space"], full["bag_space"])
        self.assertEqual(full["bag_space"]["used"], 3)
        self.items[0] = (255, 27, 12, 38340, 1)
        self.items.pop(1)
        self.world.play.objs[12].fields[cli.UF_ITEM_EXPIRATION] = 19
        item, = self.snapshot("expiring")["bags"]
        self.assertEqual((item["slot"], item["expiration_seconds"]), (27, 19))
        with self.assertRaises(ValueError):
            self.snapshot("all")

    def test_timer_packet_has_full_guid_and_does_not_create_an_item(self):
        body = bytes.fromhex("ff 02 06 09 04 00 05 07 03") + struct.pack("<I", 200)
        self.world.auto(0x18C1, body)
        self.assertEqual(self.world.emit.call_args.args, ("item_time_update",))
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]),
                         {"item_guid": str(0x0807060504030201), "expiration_seconds": 200})
        self.assertEqual(len(self.snapshot("expiring")["bags"]), 2)
        for bad in (bytes(5), body[:-1], body + b"0"):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                inventory.decode_item_time(ByteReader(bad))
