import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import vignettes
from wowcli.packet import BitWriter, ByteReader


def mixed_packet():
    # Remove marker 3, add marker 2, move a marker with all GUID bytes present.
    bits = BitWriter()
    for value, width in ((1, 24), (0, 1), (1, 24), (255, 8), (8, 8),
                         (1, 24), (4, 8), (1, 20), (4, 8), (1, 20), (255, 8)):
        bits.bits(value, width)
    moved = (bytes.fromhex("07 02") + struct.pack("<ff", 7, 11) + bytes.fromhex("03 04 06 00")
             + struct.pack("<If", 79, 13) + bytes.fromhex("05 09"))
    added = struct.pack("<fIffB", 0, 81, 4, 3, 3)
    return bits.flush() + moved + bytes([2]) + added + bytes.fromhex("03 06 02 07 00 05 04 03 09")


class VignetteTests(unittest.TestCase):
    def setUp(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = self.world = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.emit, w.send_packet = Mock(), Mock()
        w.map_id, w.pos = 870, (0, 0, 0)
        w.client_catalog = Mock()
        w.client_catalog.lookup.side_effect = lambda kind, entry: {"name": {81: "Bufo", 79: "Huolon"}[entry]}

    def query(self, args=""):
        cli.run_verb(self.world, None, "vignettes " + args, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])["markers"]

    def test_wire_order_sorting_search_and_map_transfer(self):
        w = self.world
        w.vignettes[3] = {}
        w.auto(0x0CBE, mixed_packet())
        self.assertEqual(w.emit.call_args.args, ("vignette_update",))
        self.assertEqual(json.loads(w.emit.call_args.kwargs["data"])["removed"], ["3"])
        a, b = self.query()
        self.assertEqual((a["guid"], a["distance"], a["name"]), ("2", 5, "Bufo"))
        self.assertEqual((b["guid"], b["position"]), (str(0x0807060504030201), [11, 13, 7]))
        self.assertEqual(self.query("hUo"), [b])
        self.assertEqual(self.query("81"), [a])
        self.assertEqual(self.query("8"), [])
        w.client_catalog.lookup.side_effect = FileNotFoundError
        self.assertIsNone(self.query("81")[0]["name"])
        w.auto(cli.SMSG_NEW_WORLD, struct.pack("<fIfff", 0, 0, 1, 2, 3))
        self.assertFalse(w.vignettes)

    def test_force_reset_and_partial_updates(self):
        w = self.world
        payload = mixed_packet()
        w.auto(vignettes.UPDATE, payload)
        for raw in (payload[:-1], payload + bytes(1), bytes([255]) * 20,
                    payload[:-9] + bytes([5]) + payload[-8:]):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                vignettes.receive(w, ByteReader(raw))
            self.assertEqual(len(self.query()), 2)
        w.auto(vignettes.UPDATE, bytes(3) + bytes([128]) + bytes(11))
        self.assertEqual(self.query(), [])

    def test_wait_for_position_before_returning_markers(self):
        self.world.pos = None
        with self.assertRaisesRegex(ValueError, "wait for"):
            self.query()
