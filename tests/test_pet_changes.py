import json
import struct
import unittest
from unittest.mock import Mock, patch

from wowcli import cli
from wowcli.gameplay.pets import changes
from wowcli.packet import ByteReader


PET_ID = str(0x0807060504030201)
FULL = (bytes.fromhex("00 00 3c a6 1b 03 e6 9c 88 e5 bd b1")
        + struct.pack("<IIBIIHBII", 135, 40, 0, 12, 13, 8, 4, 7385, 145)
        + bytes.fromhex("06 03 02 05") + struct.pack("<HBHB", 25, 9, 1, 7)
        + struct.pack("<IH", 5556, 1))
BASIC = (bytes.fromhex("00 00 23 10 02") + struct.pack("<IIBIIIIHIH", 80, 41, 3, 4, 7, 15, 100, 0, 101, 1))
EMPTY = bytes.fromhex("00 00 00 90 02 00")
SLOT = bytes.fromhex("00 00 00 93 fc 00 05 02 03 06 04 07 09 02")
REMOVED = bytes.fromhex("ff 06 03 09 00 04 05 07 02")


class PetChangeTests(unittest.TestCase):
    def setUp(self):
        self.history = changes.Changes()
        self.world = Mock()

    def decode(self, op, body):
        self.history.receive(self.world, op, ByteReader(body))
        return json.loads(self.world.emit.call_args.kwargs["data"])

    def test_incremental_update_uses_its_own_layout(self):
        self.assertEqual(self.decode(changes.UPDATED, FULL), {
            "pet_id": PET_ID, "kind": "updated", "notification": True, "nickname": "月影",
            "health": 135, "max_health": 145, "species": 40, "creature": 7385, "display": 5556,
            "level": 1, "quality": 3, "quality_name": "rare", "breed": 8, "flags": 1,
            "power": 12, "speed": 13, "xp": 25,
        })
        pet = self.decode(changes.UPDATED, BASIC)
        self.assertEqual((pet["pet_id"], pet["nickname"], pet["notification"]), ("2", "", False))
        self.assertEqual((pet["quality"], pet["flags"], pet["breed"]), (0, 0, 0))

    def test_single_slot_and_removal_have_independent_masks(self):
        self.assertEqual(self.decode(changes.SLOT, EMPTY),
                         {"kind": "slot", "slot": 1, "pet_id": "0", "notification": True})
        self.assertEqual(self.decode(changes.SLOT, SLOT),
                         {"kind": "slot", "slot": 3, "pet_id": PET_ID, "notification": False})
        last = self.decode(changes.REMOVED, REMOVED)
        self.assertEqual(last, {"kind": "removed", "pet_id": PET_ID})
        self.assertEqual(self.history.query(["limit=1"]), {"changes": [last]})
        self.assertEqual(self.history.query(["limit=0"]), {"changes": []})
        self.assertEqual(len(self.history.query([])["changes"]), 3)
        with self.assertRaisesRegex(ValueError, "pet-changes"):
            self.history.query(["limit=51"])

    def test_invalid_notice_is_never_published(self):
        for op, data in ((changes.UPDATED, bytes(5)), (changes.REMOVED, bytes(1)),
                         (changes.SLOT, EMPTY[:-1] + bytes([3])), (changes.SLOT, bytes(7)),
                         (changes.UPDATED, FULL[:-1]), (changes.REMOVED, REMOVED + bytes(1))):
            with self.assertRaises((ValueError, IndexError, struct.error)):
                self.decode(op, data)
        self.world.emit.assert_not_called()
        self.assertFalse(self.history.history)

    def test_world_routes_only_valid_notices_and_preserves_snapshot(self):
        with patch("wowcli.cli.socket.create_connection"):
            w = cli.WorldClient("localhost", 8085, b"test" * 10, "test")
        w.emit, w.send_packet = Mock(), Mock()
        w.battle_pet_journal_body = b"original"
        w.auto(changes.UPDATED, FULL)
        w.auto(changes.SLOT, EMPTY)
        with patch("wowcli.cli.log"):
            w.auto(changes.UPDATED, FULL[:5])
        w.auto(changes.REMOVED, REMOVED)
        self.assertEqual([x["kind"] for x in w.pet_changes.query([])["changes"]],
                         ["updated", "slot", "removed"])
        self.assertEqual(w.battle_pet_journal_body, b"original")
        w.send_packet.assert_not_called()
