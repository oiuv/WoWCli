import json
import struct
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import item_destroy as destroy


GUID = 0x4000000000000061


class DestroyTests(unittest.TestCase):
    def setUp(self):
        self.bags = [(255, 23, GUID, 7073, 20), (255, 24, GUID + 1, 7074, 3), (19, 0, GUID + 2, 7073, 4)]
        self.packets = []
        self.templates = SimpleNamespace(fetch=Mock(), records={7073: SimpleNamespace(name="Fang", flags=0)})
        self.world = SimpleNamespace(
            play=SimpleNamespace(inventory=lambda: self.bags, me=lambda: object(), _wait=lambda cond, timeout: cond(),
                                 item_count=lambda item: sum(row[4] for row in self.bags if row[3] == item)),
            item_templates=self.templates, emit=Mock(), send_packet=self.receive)

    def receive(self, opcode, packet):
        self.assertEqual(opcode, 0x26)
        amount, slot, bag = struct.unpack("<iBB", packet)
        self.packets.append((bag, slot, amount))
        row = next(it for it in self.bags if it[:2] == (bag, slot))
        self.assertGreater(amount, 0)
        self.assertLessEqual(amount, row[4])
        self.bags.remove(row)
        if amount < row[4]:
            self.bags.append((*row[:4], row[4] - amount))

    def execute(self, line):
        args = line.split()
        result = destroy.execute(self.world, cli.BitWriter, args, *cli._kv_split(args))
        self.assertEqual(self.world.emit.call_args.args, ("item_destroy",))
        self.assertEqual(json.loads(self.world.emit.call_args.kwargs["data"]), result)
        return result

    def test_preview_then_remove_a_total_across_two_stacks(self):
        before = list(self.bags)
        preview = self.execute("7073 count=7 preview=1")
        self.assertEqual([(r["bag"], r["count"]) for r in preview["stacks"]], [(19, 4), (255, 3)])
        self.assertEqual(self.bags, before)
        self.assertEqual(self.packets, [])
        result = self.execute("7073 count=7")
        self.assertEqual(self.packets, [(19, 0, 4), (255, 23, 3)])
        self.assertEqual((result["status"], result["destroyed_count"], result["remaining_count"]), ("destroyed", 7, 17))
        self.assertIn(before[1], self.bags)

    def test_exact_guid_limits_scope_and_entry_only_preserves_all_stacks_behavior(self):
        result = self.execute(f"7073 guid={hex(GUID)} count=2")
        self.assertEqual(self.packets, [(255, 23, 2)])
        self.assertEqual(result["remaining_count"], 22)
        self.assertEqual(self.execute("7073")["destroyed_count"], 22)
        self.assertEqual(self.execute("7073")["status"], "empty")

    def test_incorrect_input_and_indestructible_records_never_send(self):
        for suffix in ("count=0", "count=-1", "count=25", "count=3 count=4", "count", "preveiw=1", "preview=no",
                       "entry=7073", "timeout=nan", f"guid={GUID + 1}", f"guid={GUID + 2} count=5"):
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                self.execute("7073 " + suffix)
        self.templates.records[7073].flags = destroy.INDESTRUCTIBLE
        with self.assertRaisesRegex(ValueError, "cannot be destroyed"):
            self.execute("7073")
        self.assertEqual(self.packets, [])

    def test_rechecks_stack_before_every_request_and_preserves_confirmed_count(self):
        def moved(op, data):
            self.receive(op, data)
            self.bags[0] = (255, 23, GUID + 8, 7073, 20)
        self.world.send_packet = moved
        result = self.execute("7073 count=10")
        self.assertEqual(self.packets, [(19, 0, 4)])
        self.assertEqual((result["status"], result["destroyed_count"]), ("inventory_changed", 4))

    def test_no_further_requests_after_rejection_or_missing_confirmation(self):
        self.world.send_packet = Mock()
        self.assertEqual(self.execute("7073")["status"], "unconfirmed")
        self.world.send_packet.assert_called_once()

        def reject(op, data):
            self.world.inventory_failure = (60, (GUID + 2, 0))
        self.world.send_packet = reject
        result = self.execute("7073")
        self.assertEqual((result["status"], result["destroyed_count"]), ("rejected", 0))
        self.assertEqual(result["stacks"][0]["reason_code"], 60)
