import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader
from wowcli.gameplay import currencies


def initial_packet():
    bits = BitWriter()
    bits.bits(2, 21)
    bits.bit(1)
    bits.bits(3, 5)
    bits.bit(1)
    bits.bit(1)
    bits.bit(0)
    bits.bits(2, 5)
    bits.bit(0)
    bits.bit(0)
    return bits.flush() + struct.pack("<7I", 25, 390, 130, 40, 100, 81, 2)


class CurrencyWalletTests(unittest.TestCase):
    def setUp(self):
        self.wallet = currencies.CurrencyWallet()
        catalog = SimpleNamespace(lookup=lambda kind, id: {"name": {390: "Conquest Points", 81: "Epicurean's Award"}[id]})
        self.world = SimpleNamespace(emit=Mock(), client_catalog=catalog)

    def test_initial_wire_flags_and_lookup(self):
        self.assertFalse(self.wallet.query(self.world, [])["received"])
        self.wallet.receive(self.world, currencies.INITIAL, ByteReader(initial_packet()))
        conquest = self.wallet.query(self.world, ["390"])["currencies"][0]
        award = self.wallet.query(self.world, ["EPICUREAN"])["currencies"][0]
        self.assertEqual(conquest, {"balance": 40, "week_earned": 25, "week_limit": 100,
                                   "season_earned": 130, "flags": 3, "id": 390, "name": "Conquest Points"})
        self.assertEqual((award["balance"], award["week_limit"], award["season_earned"]), (2, 0, None))
        self.assertEqual(self.wallet.query(self.world, ["423"]), {"received": True, "currencies": []})

    def test_update_reports_absolute_balance_and_preserves_week_limit(self):
        self.wallet.receive(self.world, currencies.INITIAL, ByteReader(initial_packet()))
        packet = struct.pack("<3IB2I", 390, 0, 55, 0xA0, 40, 145)
        self.wallet.receive(self.world, currencies.UPDATE, ByteReader(packet))
        row = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual(self.world.emit.call_args.args, ("currency_changed",))
        self.assertEqual((row["balance"], row["change"], row["week_limit"], row["week_earned"], row["season_earned"]),
                         (55, 15, 100, 40, 145))
        self.assertTrue(row["show_gain"])

    def test_cap_updates_and_new_rows_without_static_data(self):
        self.world.client_catalog.lookup = Mock(side_effect=FileNotFoundError)
        self.wallet.receive(self.world, currencies.INITIAL, ByteReader(bytes(3)))
        self.wallet.receive(self.world, currencies.WEEK_LIMIT, ByteReader(struct.pack("<2I", 1000, 390)))
        self.wallet.receive(self.world, currencies.UPDATE, ByteReader(struct.pack("<3IB", 81, 0, 1, 0x40)))
        row = json.loads(self.world.emit.call_args.kwargs["data"])
        self.assertEqual((row["id"], row["balance"], row["name"], row["change"]), (81, 1, None, None))
        self.assertFalse(row["show_gain"])
        cap = self.wallet.query(self.world, ["390"])["currencies"][0]
        self.assertEqual((cap["balance"], cap["week_limit"]), (None, 1000))

    def test_a_malformed_packet_cannot_partially_replace_state(self):
        self.wallet.receive(self.world, currencies.INITIAL, ByteReader(initial_packet()))
        with self.assertRaises((ValueError, struct.error)):
            self.wallet.receive(self.world, currencies.INITIAL, ByteReader(initial_packet()[:-1]))
        self.assertEqual(self.wallet.currencies[81].balance, 2)
