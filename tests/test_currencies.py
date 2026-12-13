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
                                   "season_earned": 130, "flags": 3, "id": 390, "name": "Conquest Points",
                                    "backpack": False, "inactive": False})
        self.assertEqual((award["balance"], award["week_limit"], award["season_earned"]), (2, 0, None))
        self.assertEqual(self.wallet.query(self.world, ["423"]), {"received": True, "currencies": []})

    def test_flags_preserve_other_bits_across_multiple_requests_and_relogin(self):
        self.wallet.receive(self.world, currencies.INITIAL, ByteReader(initial_packet()))
        self.world.send_packet = Mock()

        def change(line):
            return self.wallet.change_flag(self.world, line.split())

        self.assertEqual(change("390 backpack off")["status"], "unchanged")
        self.world.send_packet.assert_not_called()
        self.assertEqual(change("Conquest Points backpack on")["status"], "requested")
        self.world.send_packet.assert_called_once_with(0x03E4, struct.pack("<II", 7, 390))
        self.assertEqual(change("390 backpack on")["status"], "pending")
        self.assertEqual(change("390 inactive on")["requested_flags"], 15)
        self.assertEqual(change("390 backpack off")["requested_flags"], 11)
        self.assertEqual(self.world.send_packet.call_count, 3)
        self.world.send_packet.assert_called_with(0x03E4, struct.pack("<II", 11, 390))
        packet = struct.pack("<3IB", 390, 0, 41, 0x40)
        self.wallet.receive(self.world, currencies.UPDATE, ByteReader(packet))
        row = self.wallet.describe(self.world, 390)
        self.assertFalse(row["inactive"])
        self.assertEqual(row["pending_flags"], {"flags": 11, "backpack": False, "inactive": True})

        def refresh(currency_id, flags):
            bits = BitWriter()
            bits.bits(1, 21)
            bits.bits(flags << 2, 8)
            packet = bits.flush() + struct.pack("<2I", currency_id, 41)
            self.wallet.receive(self.world, currencies.INITIAL, ByteReader(packet))

        refresh(81, 4)
        self.assertTrue(self.wallet.describe(self.world, 81)["backpack"])
        self.assertIn(390, self.wallet.pending_flags)
        refresh(390, 11)
        self.assertTrue(self.wallet.describe(self.world, 390)["inactive"])
        self.assertNotIn("pending_flags", self.wallet.describe(self.world, 390))

    def test_flag_selection_requires_one_known_mask_and_counts_pending_slots(self):
        self.world.send_packet = Mock()
        self.wallet.currencies = {cid: currencies.Currency(0, flags=4) for cid in range(1, 4)}
        self.wallet.currencies[4] = currencies.Currency(0, flags=0)
        self.wallet.currencies[5] = currencies.Currency(week_limit=100)
        self.wallet.names = {cid: "Test " + str(cid) for cid in range(1, 6)}

        def change(line):
            return self.wallet.change_flag(self.world, line.split())

        for line in ("5 inactive on", "6 backpack off", "test inactive on", "1 foo on", "1 backpack maybe"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                change(line)
        self.assertEqual(change("4 backpack on")["status"], "backpack_full")
        self.world.send_packet.assert_not_called()
        self.assertTrue(change("1 backpack off")["request_sent"])
        self.assertTrue(change("4 backpack on")["request_sent"])
        self.assertEqual(change("1 backpack on")["status"], "backpack_full")
        self.assertEqual(self.world.send_packet.call_count, 2)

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

    def test_weekly_reset_clears_earned_preserving_wallet_and_pending_actions(self):
        self.assertIn(0x023E, currencies.REPLIES)
        self.wallet.receive(self.world, currencies.INITIAL, ByteReader(initial_packet()))
        self.wallet.pending_flags[390] = 7
        packet = struct.pack("<3IB2I", 390, 0, 55, 0xA0, 40, 145)
        self.wallet.receive(self.world, currencies.UPDATE, ByteReader(packet))
        self.wallet.currencies[81] = self.wallet.currencies[81]._replace(week_earned=1)
        before = self.wallet.observation(390)
        self.wallet.receive(self.world, 0x023E, ByteReader(b""))
        self.assertEqual(self.world.emit.call_args.args, ("currency_week_reset",))
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]), {"cleared_ids": [81, 390]})
        self.assertEqual(self.wallet.observation(390), before)
        self.assertEqual(self.wallet.currencies[390], currencies.Currency(55, 0, 100, 145, 3))
        self.assertEqual(self.wallet.currencies[81], currencies.Currency(2, 0, 0, None, 2))
        self.assertEqual(self.wallet.pending_flags, {390: 7})
        self.wallet.receive(self.world, 0x023E, ByteReader(b""))
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]), {"cleared_ids": []})

    def test_weekly_reset_needs_empty_body_and_does_not_invent_balances(self):
        self.wallet.currencies[390] = currencies.Currency(week_limit=100)
        self.wallet.currencies[81] = currencies.Currency(5, 1)
        with self.assertRaises(ValueError):
            self.wallet.receive(self.world, 0x023E, ByteReader(b"\x01"))
        self.world.emit.assert_not_called()
        self.assertEqual(self.wallet.currencies[81].week_earned, 1)
        self.wallet.receive(self.world, 0x023E, ByteReader(b""))
        self.assertFalse(self.wallet.received)
        self.assertEqual(self.wallet.currencies[390], currencies.Currency(None, 0, 100))
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]), {"cleared_ids": [81]})

    def test_a_malformed_packet_cannot_partially_replace_state(self):
        self.wallet.receive(self.world, currencies.INITIAL, ByteReader(initial_packet()))
        with self.assertRaises((ValueError, struct.error)):
            self.wallet.receive(self.world, currencies.INITIAL, ByteReader(initial_packet()[:-1]))
        self.assertEqual(self.wallet.currencies[81].balance, 2)
