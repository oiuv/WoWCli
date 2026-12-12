import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.client_data import ClientCatalog, ClientTable
from wowcli.gameplay import bank, merchant


class BankSlotTests(unittest.TestCase):
    def setUp(self):
        self.player = cli.TrackedObject(50, 4)
        self.player.fields[cli.UF_PLAYER_BYTES_2] = 0x01001234
        self.money = 5000
        self.npc = SimpleNamespace(guid=0xF100000000000034)
        self.play = SimpleNamespace(me=lambda: self.player, objs={}, money_copper=lambda: self.money,
                                    _wait=lambda check, timeout: check(), is_dead=lambda: False,
                                    goto_object=Mock(return_value=self.npc), bank_inventory=lambda: [])
        prices = struct.pack("<4s4I4I", b"WDBC", 2, 2, 8, 0, 1, 1000, 2, 10000)
        catalog = ClientCatalog()
        catalog.tables["bank-slot-prices"] = (ClientTable(prices), "BankBagSlotPrices.dbc")
        self.replies = {}
        self.world = SimpleNamespace(play=self.play, send_packet=Mock(side_effect=self.receive), emit=Mock(),
                                     npc_services=SimpleNamespace(replies=self.replies), client_catalog=catalog)
        self.mode = "bought"

    def receive(self, opcode, payload):
        if opcode == bank.BANKER_ACTIVATE:
            self.replies[bank.SHOW_BANK] = self.npc.guid
        elif opcode == bank.BUY_BANK_SLOT:
            self.assertEqual(payload.hex(), "84f035")
            if self.mode == "rejected":
                self.replies[merchant.BUY_FAILED] = (2, 0, 0)
                return
            if self.mode != "money_only":
                self.player.fields[cli.UF_PLAYER_BYTES_2] += 1 << 16
            if self.mode != "slot_only":
                self.money -= 1000

    def run_command(self, line):
        cli.run_verb(self.world, None, line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_quote_and_confirm_then_reject_stale_confirmation(self):
        result = self.run_command("bank-buy-slot 2456")
        self.assertEqual((result["status"], result["next_slot"], result["price_copper"]), ("preview", 67, 1000))
        self.world.send_packet.assert_called_once()
        result = self.run_command("bank-buy-slot 2456 67 1000")
        self.assertEqual(self.world.emit.call_args.args, ("bank_slot_purchase",))
        self.assertEqual((result["status"], result["unlocked_after"], result["spent_copper"]), ("bought", 1, 1000))
        repeat = self.run_command("bank-buy-slot 2456 67 1000")
        self.assertEqual((repeat["status"], repeat["next_slot"]), ("quote_changed", 68))
        self.assertEqual(self.run_command("bank-buy-slot 2456 68 10000")["status"], "insufficient_funds")
        self.assertEqual(self.money, 4000)

    def test_locked_slots_need_known_local_price_and_stop_after_seven(self):
        self.player.fields[cli.UF_PLAYER_BYTES_2] = 2 << 16
        self.assertEqual(self.run_command("bank-buy-slot 2456 69 100000")["status"], "price_unavailable")
        self.player.fields[cli.UF_PLAYER_BYTES_2] = 7 << 16
        self.assertEqual(self.run_command("bank-buy-slot 2456")["status"], "at_limit")
        self.assertEqual(self.world.send_packet.call_count, 2)

    def test_realm_error_and_incomplete_confirmation(self):
        self.mode = "rejected"
        result = self.run_command("bank-buy-slot 2456 67 1000")
        self.assertEqual((result["status"], result["reason_code"]), ("rejected", 2))
        for self.mode in ("slot_only", "money_only"):
            self.player.fields[cli.UF_PLAYER_BYTES_2] = 0
            self.assertEqual(self.run_command("bank-buy-slot 2456 67 1000")["status"], "unconfirmed")

    def test_listing_equipped_and_empty_slots(self):
        self.player.fields[cli.UF_PLAYER_BYTES_2] = 2 << 16
        self.player.fields[cli.UF_PLAYER_INV_SLOTS + 2 * 67] = 91
        self.play.objs[91] = SimpleNamespace(entry=4238, u32=lambda field: 6)
        row = self.run_command("bank-list 2456")["bag_slots"]
        self.assertEqual(row["unlocked"], 2)
        self.assertEqual(row["slots"][0], {"slot": 67, "guid": "91", "entry": 4238, "capacity": 6, "used": 0})
        self.assertIsNone(row["slots"][1]["guid"])

    def test_invalid_confirmation_does_not_walk(self):
        for line in ("bank-buy-slot 2456 67", "bank-buy-slot 2456 67 -1", "bank-buy-slot"):
            with self.assertRaises(ValueError):
                self.run_command(line)
        self.play.goto_object.assert_not_called()
