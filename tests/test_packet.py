"""Shared wire primitives used by character selection and gameplay."""

import struct
import unittest

from wowcli.packet import BitWriter, ByteReader, PacketGuid, guid_byte_seq, guid_mask_bits, packed_guid, player_guid


class PacketTests(unittest.TestCase):
    def test_cross_byte_bits_with_padding_and_aligned_data(self):
        writer = BitWriter()
        writer.bits(0b101, 3)
        writer.bits(0b100110, 6)
        writer.bit(1)
        header = writer.flush()
        self.assertEqual(header, bytes([0xB3, 0x40]))
        self.assertEqual(writer.flush(), header)
        reader = ByteReader(header + struct.pack("<Hif", 0x1203, -12345, 2.5))
        self.assertEqual((reader.read_bits(3), reader.read_bits(6), reader.read_bit()), (5, 38, 1))
        self.assertEqual((reader.read_u16(), reader.read_i32(), reader.read_f32()), (0x1203, -12345, 2.5))
        self.assertEqual(reader.remaining(), 0)

    def test_all_guid_presence_masks_and_xor_of_one(self):
        masks = (6, 3, 0, 1, 5, 7, 2, 4)
        order = (1, 6, 5, 2, 4, 3, 7, 0)
        for mask in range(256):
            raw = bytes(i + 1 if mask & (1 << i) else 0 for i in range(8))
            number = int.from_bytes(raw, "little")
            expected = bytes([sum(bool(raw[i]) << (7 - j) for j, i in enumerate(masks))])
            expected += bytes(raw[i] ^ 1 for i in order if raw[i])
            self.assertEqual(packed_guid(number, masks, order), expected)
            reader, guid = ByteReader(expected), PacketGuid()
            guid.masks(reader, masks)
            guid.seqs(reader, order)
            self.assertEqual(guid.value(), number)
            self.assertEqual(reader.remaining(), 0)

    def test_player_guid_with_extra_bits_and_split_sequence(self):
        number = player_guid(0x1234)
        self.assertEqual(number, 0x0700000000001234)
        self.assertEqual(guid_mask_bits(number, range(8), [(3, 2)]), b"\xc1\xc0")
        self.assertEqual(guid_byte_seq(number, (7, 2, 0)), b"\x06\x35")
