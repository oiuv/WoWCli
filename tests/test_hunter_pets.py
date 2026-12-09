import struct
import unittest

from wowcli.cli import ByteReader
from wowcli.gameplay.pets import hunter


def stable_packet(second_slot=54):
    first_name = "Wolf".encode("utf-8")
    second_name = "\u6797\u718a".encode("utf-8")
    header = (0x50 << 35) | (2 << 16) | (len(first_name) << 8) | len(second_name)
    return (
        (header << 5).to_bytes(6, "big")
        + struct.pack("<IIBI", 525, 90, 1, 903) + first_name + struct.pack("<II", 123, 1)
        + struct.pack("<IIBI", 822, 90, 2, 1006) + second_name + struct.pack("<II", 124, second_slot)
        + b"\x00\x04"
    )


class HunterStableTest(unittest.TestCase):
    def test_list_decodes_names_pet_ids_and_packed_npc(self):
        npc, pets = hunter.decode_list(ByteReader(stable_packet()))
        self.assertEqual(npc, 0x0100000000000005)
        self.assertEqual(pets, [
            {"pet_id": 123, "entry": 525, "name": "Wolf", "level": 90, "display": 903,
             "slot": "active:2", "server_slot": 1},
            {"pet_id": 124, "entry": 822, "name": "\u6797\u718a", "level": 90, "display": 1006,
             "slot": "stable:50", "server_slot": 54},
        ])

    def test_rejects_a_slot_beyond_the_stable(self):
        with self.assertRaisesRegex(ValueError, "invalid stable pet slot"):
            hunter.decode_list(ByteReader(stable_packet(second_slot=55)))
        with self.assertRaisesRegex(ValueError, "stable:50"):
            hunter.parse_slot("stable:51")

    def test_slot_labels_round_trip_at_each_boundary(self):
        for slot, label in ((0, "active:1"), (4, "active:5"), (5, "stable:1"), (54, "stable:50")):
            self.assertEqual(hunter.slot_label(slot), label)
            self.assertEqual(hunter.parse_slot(label), slot)


if __name__ == "__main__":
    unittest.main()
