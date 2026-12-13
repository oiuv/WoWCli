import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import titles


class TitleTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.char_guid, w.char_name = cli.player_guid(5), "Seryne"
        self.player = cli.TrackedObject(w.char_guid, 4)
        self.player.fields.update({cli.UF_UNIT_BYTES_0: 1 << 24, cli.UF_PLAYER_KNOWN_TITLES + 1: 1})
        w.play.objs[w.char_guid] = self.player
        w.emit, w.send_packet = Mock(), Mock()
        w.play._wait = Mock()
        strings = b"\0Lord %s\0Lady %s\0"
        row = struct.pack("<6I", 45, 0, 1, 9, 32, 0)
        table = ClientTable(struct.pack("<4s4I", b"WDBC", 1, 6, 24, len(strings)) + row + strings)
        w.client_catalog = ClientCatalog()
        w.client_catalog.tables["title"] = table, "dbc/CharTitles.dbc"

    def command(self, line):
        cli.run_verb(self.w, None, line, strict=True)
        return json.loads(self.w.emit.call_args.kwargs["data"])

    def test_id_to_index_and_confirmed_display_or_clear(self):
        self.assertEqual(self.w.client_catalog.lookup("title", 45)["index"], 32)
        item, = self.command("titles")["known"]
        self.assertEqual((item["id"], item["name"], item["display"]), (45, "Lady", "Lady Seryne"))
        self.w.play._wait.side_effect = lambda *a, **kw: self.player.fields.update({cli.UF_PLAYER_TITLE: 32})
        result = self.command("title-set 45")
        self.w.send_packet.assert_called_once_with(0x03C7, struct.pack("<i", 32))
        self.assertEqual(result["status"], "changed")
        self.assertEqual(self.command("title-set lady")["status"], "already_selected")
        self.w.send_packet.assert_called_once()
        self.assertEqual(self.command("title-set none")["status"], "unconfirmed")
        self.w.send_packet.assert_called_with(0x03C7, struct.pack("<i", -1))

    def test_notices_are_not_ownership_and_clear_is_explicit(self):
        self.w.auto(titles.EARNED, struct.pack("<I", 33))
        self.w.auto(titles.LOST, struct.pack("<I", 32))
        result = self.command("titles limit=1")
        self.assertEqual(result["known"][0]["index"], 32)
        self.assertEqual(result["recent"], [{"id": 45, "index": 32, "change": "lost"}])
        for arg in ("index=33", "32", "0", "missing"):
            self.assertEqual(self.command("title-set " + arg)["status"], "not_owned")
        for arg in ("index=0", "index=256", "index=-1", ""):
            with self.assertRaises(ValueError):
                self.command("title-set " + arg)
        self.w.send_packet.assert_not_called()

    def test_missing_catalog_still_allows_owned_index(self):
        with patch.object(self.w.client_catalog, "_table", side_effect=FileNotFoundError):
            self.assertFalse(self.command("titles")["data_available"])
            self.assertEqual(self.command("title-set 45")["status"], "data_unavailable")
            self.assertEqual(self.command("title-set index=32")["status"], "unconfirmed")
            self.w.send_packet.assert_called_once_with(titles.SET, struct.pack("<i", 32))
