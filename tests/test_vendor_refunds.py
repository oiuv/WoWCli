import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import character_stats, inventory, services, vendor_refunds as refunds


GUID = 0x4000000000000061
TOKEN = struct.pack("<II", 1, 78178).ljust(40, b"\0")
POINTS = struct.pack("<II", 1250, 395).ljust(40, b"\0")
RAW_POINTS = struct.pack("<II", 125000, 395).ljust(40, b"\0")
INFO = (b"\x18" + struct.pack("<I", 50) + TOKEN + struct.pack("<II", 100, 0)
        + POINTS + bytes.fromhex("4160"))
SUCCESS = bytes.fromhex("070000") + RAW_POINTS + TOKEN + struct.pack("<I", 50) + bytes.fromhex("4160")
FAILURE = bytes.fromhex("06000a4160")


class VendorRefundTests(unittest.TestCase):
    def setUp(self):
        self.rows = [(255, 23, GUID, 76985, 1)]
        self.flags = inventory.REFUNDABLE
        self.total = 170
        self.receipt = SUCCESS
        self.balance = (100, 1)
        self.copper = 1500
        self.items = {76985: 1, 78178: 0}
        self.sent = []
        self.info = INFO
        self.world = SimpleNamespace(
            play=SimpleNamespace(
                inventory=lambda: self.rows, money_copper=lambda: self.copper,
                objs={GUID: SimpleNamespace(entry=76985, u32=lambda field: self.flags)},
                me=lambda: True, player_level=lambda: 90, item_count=self.items.get,
                _wait=lambda check, timeout: check()),
            npc_services=services.NpcServices(), send_packet=self.respond, emit=Mock(),
            char_guid=1, char_name="Test", currency_wallet=SimpleNamespace(observation=lambda key: self.balance),
            client_catalog=SimpleNamespace(lookup=lambda kind, key: {"precision": 100}))

    def respond(self, opcode, payload):
        self.sent.append((opcode, payload.hex()))
        if opcode == refunds.INFO_REQUEST:
            self.world.npc_services.receive(refunds.INFO, cli.ByteReader(self.info))
        elif opcode == character_stats.PLAYED_TIME_REQUEST:
            self.world.played_time_reply = (self.total, 10, 0)
        elif opcode == refunds.RETURN_REQUEST:
            self.world.npc_services.receive(refunds.RESULT, cli.ByteReader(self.receipt))
            if self.receipt != FAILURE:
                self.rows.clear()
                self.items.update({76985: 0, 78178: 1})
                self.copper += 50
                self.balance = (1350, 2)

    def request(self, suffix=""):
        cli.run_verb(self.world, None, f"vendor-refund {GUID}{suffix}", strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("vendor_refund",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_preview_reads_server_time_and_does_not_return_the_item(self):
        result = self.request()
        self.assertEqual((result["status"], result["remaining_seconds"]), ("preview", 7130))
        self.assertEqual(result["quote"], {"guid": str(GUID), "purchase_played_seconds": 100,
                                           "paid_copper": 50, "items": [{"id": 78178, "count": 1}],
                                           "currencies": [{"id": 395, "amount": 1250}]})
        self.assertEqual(self.sent, [(0x1258, "484160"), (0x03F6, "00")])

    def test_confirms_guid_removed_and_all_three_deltas(self):
        result = self.request(" confirm=1")
        self.assertEqual(self.sent[-1], (0x074B, "054160"))
        self.assertEqual(result["status"], "refunded")
        self.assertEqual(result["received_items"], [{"id": 78178, "count": 1}])
        self.assertEqual(result["received_currencies"], [{"id": 395, "amount": 1250, "raw_amount": 125000}])
        self.assertEqual(result["received_copper"], 50)
        self.assertTrue(result["item_removed"])

    def test_fresh_receipt_alone_is_insufficient(self):
        self.world.currency_wallet.observation = lambda key: (100, 1)
        result = self.request(" confirm=1")
        self.assertEqual(result["status"], "unverified")
        self.assertIsNone(result["received_currencies"][0]["amount"])

    def test_wrong_receipt_currency_amount(self):
        self.receipt = SUCCESS.replace(RAW_POINTS, POINTS)
        self.assertEqual(self.request(" confirm=1")["status"], "unverified")

    def test_missing_precision_cannot_validate_a_currency_receipt(self):
        self.world.client_catalog.lookup = lambda kind, key: None
        self.assertEqual(self.request(" confirm=1")["status"], "unverified")

    def test_rejection_has_no_cost_section(self):
        self.receipt = FAILURE
        result = self.request(" confirm=1")
        self.assertEqual((result["status"], result["reason_code"]), ("rejected", 10))

    def test_expiry_uses_played_seconds(self):
        self.total = 7300
        self.assertEqual(self.request()["status"], "preview")
        self.total += 1
        self.assertEqual(self.request(" confirm=1")["status"], "expired")
        self.total = 99
        self.assertEqual(self.request(" confirm=1")["status"], "unconfirmed")
        self.assertNotIn(refunds.RETURN_REQUEST, [row[0] for row in self.sent])

    def test_stale_or_unrelated_reply_cannot_authorize_a_return(self):
        self.world.npc_services.receive(refunds.INFO, cli.ByteReader(INFO))
        self.info = INFO[:-1] + b"\x61"
        self.assertEqual(self.request(" confirm=1")["status"], "unconfirmed")
        self.assertEqual(len(self.sent), 1)

    def test_unsafe_input_and_nonrefundable_instances(self):
        for arg in (" confirm=0", " confirm=1 unknown"):
            with self.assertRaises(ValueError):
                self.request(arg)
        self.flags = 0
        self.assertEqual(self.request(" confirm=1")["status"], "not_refundable")
        self.assertFalse(self.sent)

    def test_corrupt_responses(self):
        for opcode, payload in ((refunds.INFO, INFO + b"x"), (refunds.RESULT, SUCCESS + b"x"),
                                (refunds.RESULT, bytes.fromhex("0600004160"))):
            with self.assertRaises(ValueError):
                self.world.npc_services.receive(opcode, cli.ByteReader(payload))
