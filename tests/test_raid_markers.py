import json
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, run_verb
from wowcli.gameplay import party, raid_markers


def packet(mask):
    bits = BitWriter()
    active = [i for i in range(5) if mask & (1 << i)]
    bits.bits(len(active), 3)
    for _ in active:
        bits.bits(1, 8)
    rows = [struct.pack("<ffBfI", 30.0, 10.0, (i + 10) ^ 1, 40.0, 571) for i in active]
    return struct.pack("<BI", 0, mask) + bits.flush() + b"".join(rows)


class RaidMarkerTests(unittest.TestCase):
    def setUp(self):
        self.party = party.Party()
        self.group = {"guid": "40", "leader_guid": "10", "slot": 0, "group_type": 2, "raid": True,
                      "members": [{"guid": "10", "name": "Self", "assistant": False}], "loot_method": 0}
        self.party.rosters[0] = self.group
        self.world = SimpleNamespace(char_guid=10, party=self.party, emit=Mock(), send_packet=Mock(),
                                     casts=Mock(), play=SimpleNamespace(_wait=lambda check, _: check()),
                                     pos=[10, 30, 40], map_id=571)

    def receive(self, mask):
        self.party.receive(self.world, 0x008A, ByteReader(packet(mask)))

    def command(self, args=""):
        run_verb(self.world, None, "raid-marker " + args, strict=True)
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_observation_mask_coordinates_and_group_lifetime(self):
        self.assertEqual(self.command()["status"], "unobserved")
        self.receive(0x15)
        rows = self.command()["markers"]
        self.assertEqual([r["color"] for r in rows], ["blue", "purple", "yellow"])
        self.assertEqual(rows[0]["position"], self.world.pos)
        self.assertEqual(rows[0]["distance"], 0)
        self.world.map_id = 0
        self.assertIsNone(self.command()["markers"][2]["distance"])
        self.receive(0)
        self.assertEqual(self.command()["status"], "observed")
        self.assertEqual(self.command()["markers"], [])
        self.party._set_roster(self.world, 0, None)
        self.assertEqual(self.party.markers, {})
        self.assertEqual(self.command()["status"], "not_grouped")

    def test_placement_requires_a_new_object_at_the_destination(self):
        def cast(*args, **options):
            self.receive(8)
            return {"status": "executed"}

        self.world.casts.run.side_effect = cast
        self.assertEqual(self.command("red at=10,30,40")["status"], "placed")
        self.world.casts.run.assert_called_once_with(self.world, 84999, None, 3.0, destination=(10, 30, 40))
        self.assertEqual(self.command("red")["status"], "unconfirmed")
        self.assertEqual(self.command("red at=1,2,3")["status"], "unconfirmed")
        self.world.casts.run.side_effect = None
        self.world.casts.run.return_value = {"status": "rejected", "reason": 56}
        self.assertEqual(self.command("yellow")["reason"], 56)

    def test_clear_only_confirms_after_the_matching_broadcast(self):
        self.receive(3)
        self.world.send_packet.side_effect = lambda *_: self.receive(1)
        self.assertEqual(self.command("clear green")["status"], "cleared")
        self.world.send_packet.assert_called_with(0x1443, bytes([1]))
        self.assertEqual(self.command("clear all")["status"], "unconfirmed")
        self.world.send_packet.side_effect = lambda *_: self.receive(0)
        self.assertEqual(self.command("clear all")["status"], "cleared")
        self.world.send_packet.assert_called_with(0x1443, bytes([255]))

    def test_permission_and_bad_input_checks(self):
        self.group["leader_guid"] = "20"
        self.assertEqual(self.command("blue")["status"], "not_leader_or_assistant")
        self.assertEqual(self.command("clear all")["status"], "not_leader_or_assistant")
        for request in ("orange", "red at=nan,2,3", "clear", "clear orange", "clear blue red"):
            with self.assertRaises(ValueError):
                self.command(request)
        self.world.send_packet.assert_not_called()
        self.world.casts.run.assert_not_called()
        for raw in (packet(32), packet(2) + b"X", packet(2)[:-2]):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                raid_markers.decode(ByteReader(raw))
