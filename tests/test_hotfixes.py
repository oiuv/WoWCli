import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import hotfixes
from wowcli.packet import ByteReader


def packet(*records):
    header = (len(records) << 4).to_bytes(3, "big")
    return header + b"".join(struct.pack("<III", *record) for record in records)


class HotfixTests(unittest.TestCase):
    def test_filter_last_notice_and_paginate_with_unknown_table(self):
        index = hotfixes.HotfixIndex()
        self.assertEqual(index.query([])["status"], "unavailable")
        body = packet((123, 32549, hotfixes.ITEM_SPARSE_HASH), (80, 32549, hotfixes.ITEM_SPARSE_HASH),
                      (96, 1, 0x1234), (99, 32549, hotfixes.ITEM_BASE_HASH))
        index.receive(ByteReader(body))
        page = index.query(["limit=2"])
        self.assertEqual((page["total"], page["next_offset"]), (3, 2))
        self.assertEqual(page["records"], index.for_item(32549)[::-1])
        rest = index.query(["offset=2"])
        self.assertIsNone(rest["next_offset"])
        self.assertIsNone(rest["records"][0]["table"])
        self.assertEqual(rest["records"][0]["table_hash"], 0x1234)
        for table in ("item-sparse", "2442913102", "0x919BE54E"):
            record, = index.query(["table=" + table, "entry=32549"])["records"]
            self.assertEqual(record["timestamp"], 123)
        self.assertEqual(index.query(["entry=33221"])["records"], [])
        for args in (["entry=-1"], ["limit=0"], ["limit=201"], ["offset=-1"], ["table=no"],
                     ["entry=1", "entry=2"], ["item"], ["table=0x100000000"]):
            with self.subTest(args=args), self.assertRaises(ValueError):
                index.query(args)

    def test_ingame_query_is_local_and_clears_between_characters(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.emit, w.send_packet = Mock(), Mock()
        w.auto(hotfixes.HOTFIX_INFO, packet((123, 32549, hotfixes.ITEM_SPARSE_HASH)))
        w.auto(hotfixes.HOTFIX_INFO, packet((456, 10, 100))[:-1])
        cli.run_verb(w, None, "realm-hotfixes entry=32549", strict=True)
        self.assertEqual(w.emit.call_args.args[0], "realm_hotfixes")
        result = json.loads(w.emit.call_args.kwargs["data"])
        self.assertEqual(result["records"][0]["table"], "item-sparse")
        w.send_packet.assert_not_called()
        w.reset_character_state()
        self.assertIsNone(w.realm_hotfixes.for_item(32549))
        w.auto(hotfixes.HOTFIX_INFO, packet())
        self.assertEqual(w.realm_hotfixes.query([])["status"], "ok")
        self.assertEqual(w.realm_hotfixes.for_item(32549), [])
