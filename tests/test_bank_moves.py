import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay import bank, inventory
from wowcli.gameplay.item_info import SOULBOUND


class BankMoveTests(unittest.TestCase):
    def setUp(self):
        opener = patch.object(bank, "open_at")
        self.open = opener.start()
        self.addCleanup(opener.stop)
        self.me = cli.TrackedObject(1, 4)
        self.me.fields[cli.UF_PLAYER_BYTES_2] = 1 << 16
        self.bag = cli.TrackedObject(99, 2)
        self.bag.fields[cli.UF_ENTRY] = 4238
        self.bag.fields[cli.UF_CONTAINER_NUM_SLOTS] = 6
        self.carried = [(255, 24, 99, 4238, 1), (255, 25, 98, 2589, 4)]
        self.stored = []
        self.template = SimpleNamespace(container_slots=6, bonding=0)
        self.templates = SimpleNamespace(records={4238: self.template,
                                                  2589: SimpleNamespace(container_slots=0)}, fetch=Mock())
        self.play = SimpleNamespace(me=lambda: self.me, objs={99: self.bag, 98: SimpleNamespace(entry=2589)},
                                    inventory=lambda: self.carried, bank_inventory=lambda: self.stored,
                                    carried_slot_range=lambda bag: range(23, 39) if bag == 255 else (),
                                    _wait=lambda test, timeout: test())
        self.world = SimpleNamespace(play=self.play, emit=Mock(), item_templates=self.templates,
                                     client_catalog=SimpleNamespace(lookup=lambda *args: None), send_packet=Mock())

    def move(self, positions):
        cli.run_verb(self.world, None, "bank-move 2456 " + positions, strict=True)
        self.assertEqual(self.world.emit.call_args.args, ("bank_move",))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def install(self, *args):
        self.me.fields[cli.UF_PLAYER_INV_SLOTS + 2 * 67] = 99
        self.carried.pop(0)
        if self.template.bonding == 2:
            self.bag.fields[cli.UF_ITEM_DYNAMIC_FLAGS] = SOULBOUND

    def test_install_and_remove_empty_bank_bag(self):
        self.world.send_packet.side_effect = self.install
        self.assertEqual(self.move("255 24 255 67")["status"], "moved")
        self.world.send_packet.assert_called_once_with(inventory.SWAP_ITEM, bytes.fromhex("18ffff43bc"))

        def remove(*args):
            self.me.fields[cli.UF_PLAYER_INV_SLOTS + 2 * 67] = 0
            self.carried.append((255, 31, 99, 4238, 1))

        self.world.send_packet.side_effect = remove
        self.assertEqual(self.move("255 67 255 31")["status"], "moved")

    def test_occupied_and_locked_destinations_and_non_bags(self):
        for line in ("255 24 255 68", "255 25 255 67", "255 24 67 0", "255 24 255 25", "255 24 255 67 bind=0"):
            with self.assertRaises(ValueError):
                self.move(line)
        self.world.send_packet.assert_not_called()

    def test_precise_deposit_and_nonempty_bag_guard(self):
        self.install()

        def transfer(*args):
            self.stored.append((67, 2, *self.carried.pop(0)[2:]))

        self.world.send_packet.side_effect = transfer
        self.assertEqual(self.move("255 25 67 2")["status"], "moved")
        for line in ("255 67 255 25", "67 2 67 6", "67 2 255 67"):
            with self.assertRaises(ValueError):
                self.move(line)
        self.world.send_packet.assert_called_once()

    def test_binding_requires_confirmation(self):
        self.template.bonding = 2
        self.assertEqual(self.move("255 24 255 67")["status"], "would_bind")
        self.world.send_packet.assert_not_called()
        self.world.send_packet.side_effect = self.install
        self.assertEqual(self.move("255 24 255 67 bind=1")["status"], "moved")

    def test_item_change_during_lookup_and_transfer_without_receipt(self):
        self.assertEqual(self.move("255 24 255 67")["status"], "unconfirmed")
        self.templates.fetch.side_effect = lambda *args: self.carried.pop(0)
        self.assertEqual(self.move("255 24 255 67")["status"], "inventory_changed")
        self.world.send_packet.assert_called_once()
