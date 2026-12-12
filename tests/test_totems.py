import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli import cli
from wowcli.gameplay import totems


class TotemTests(unittest.TestCase):
    def setUp(self):
        self.world = world = Mock(map_id=1)
        world.play.vehicle = False
        world.play.is_dead.return_value = False
        world.play.totems = self.tracker = totems.Totems()
        world.play.objs = {}
        world.client_catalog.lookup.return_value = {"name": "Healing Stream Totem"}
        self.guid = self.create(0x11)

    def create(self, low):
        guid = 0xF100000000002200 | low
        # Bytes 0, 1 and 7 are present. Only byte 0 precedes the slot.
        packet = struct.pack("<BIIBBBB", 0x43, 15000, 5394, low ^ 1, 2, 0x23, 0xF0)
        self.tracker.receive(self.world, cli.ByteReader(packet))
        self.world.play.objs[guid] = SimpleNamespace(entry=3527, position=lambda: (1, 2, 3))
        return guid

    def command(self, line):
        cli.run_verb(self.world, None, line, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_visible_slot_and_exact_guid_removal(self):
        row, = self.command("totems")["totems"]
        self.assertEqual((row["slot"], row["spell_id"], row["guid"]), (3, 5394, str(self.guid)))
        self.assertTrue(0 < row["remaining_ms"] <= 15000)
        self.assertEqual(row["position"], [1, 2, 3])

        def wait(check, _timeout):
            self.assertFalse(check())
            self.tracker.forget(42)
            self.assertFalse(check())
            self.tracker.forget(self.guid)
            return check()

        self.world.play._wait.side_effect = wait
        self.assertEqual(self.command(f"totem-dismiss 3 guid={self.guid}")["status"], "removed")
        self.world.send_packet.assert_called_once_with(0x1263, bytes.fromhex("022a2310f0"))
        self.assertEqual(self.command("totems")["totems"], [])

    def test_replacement_survives_late_removal_and_cannot_be_dismissed_by_stale_guid(self):
        other = self.create(0x12)
        self.tracker.forget(self.guid)
        result = self.command(f"totem-dismiss 3 guid={self.guid}")
        self.assertEqual((result["status"], result["guid"]), ("different_totem", str(other)))
        self.assertEqual(self.command("totem-dismiss 2")["status"], "empty")
        self.world.play.vehicle = True
        self.assertEqual(self.command("totem-dismiss 3")["status"], "not_controlled")
        self.world.play.vehicle = False
        self.world.play.objs.clear()
        self.assertEqual(self.command("totem-dismiss 3")["status"], "not_active")
        self.world.send_packet.assert_not_called()

    def test_timeout_and_invalid_arguments(self):
        self.world.play._wait.return_value = False
        for line in ("totems 1", "totem-dismiss", "totem-dismiss 5", "totem-dismiss 1 all"):
            with self.assertRaises(ValueError):
                self.command(line)
        self.world.send_packet.assert_not_called()
        self.assertEqual(self.command("totem-dismiss 3")["status"], "unconfirmed")
        self.assertIn(3, self.tracker.slots)
        with self.assertRaises(ValueError):
            totems.decode_created(cli.ByteReader(bytes(10)))
