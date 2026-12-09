import struct
import unittest
from unittest.mock import Mock

from wowcli.cli import BitWriter, ByteReader, packed_guid
from wowcli.gameplay.pets import hunter_care


class HunterCareTest(unittest.TestCase):
    def test_query_and_rename_use_permanent_id_and_object_guid(self):
        query = hunter_care.name_query_packet(BitWriter, 0x0100000000000005, 7)
        self.assertEqual(query, bytes.fromhex("9080060400"))
        rename = hunter_care.rename_packet(BitWriter, 7, "Luna")
        self.assertEqual(rename, bytes.fromhex("0700000001004c756e61"))

    def test_pet_name_reply_matches_the_permanent_id(self):
        name = "\u6797\u718a".encode("utf-8")
        lengths = BitWriter()
        lengths.bit(True)
        lengths.bits(0, 35)
        lengths.bit(False)
        lengths.bits(len(name), 8)
        packet = lengths.flush() + name + struct.pack("<IQ", 400, 19)
        self.assertEqual(hunter_care.decode_name_reply(ByteReader(packet)), (19, "\u6797\u718a"))

    def test_stale_name_query_does_not_confirm_a_rename(self):
        care = hunter_care.HunterPetCare()
        world = Mock()
        world.hunter_pets.names = {}

        def observe(predicate, timeout):
            care.name_reply = (73, "Oldname")
            self.assertFalse(predicate())
            care.name_reply = (73, "Bristlehide")
            self.assertTrue(predicate())
            return True

        world.play._wait.side_effect = observe
        pet = {"pet_id": 73, "guid": "487", "name": "Oldname"}
        result = care._rename(world, BitWriter, (), pet, hunter_care.CAN_RENAME, "Bristlehide")
        self.assertEqual(result["status"], "renamed")
        self.assertEqual(world.hunter_pets.names, {73: "Bristlehide"})

    def test_abandon_does_not_use_a_different_owned_pet_id(self):
        world = Mock()
        pet = {"pet_id": 73, "guid": "487", "name": "Rook"}
        with self.assertRaisesRegex(ValueError, "active pet ID"):
            hunter_care.HunterPetCare()._abandon(world, packed_guid, (), pet, hunter_care.CAN_ABANDON,
                                                "72", "confirm=1")
        world.send_packet.assert_not_called()


if __name__ == "__main__":
    unittest.main()
