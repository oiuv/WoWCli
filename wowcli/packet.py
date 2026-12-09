"""Helpers for packed 5.4.8 packet fields."""


class PacketGuid:
    def __init__(self):
        self.parts = bytearray(8)

    def masks(self, reader, order):
        for index in order:
            self.parts[index] = reader.read_bit()

    def seqs(self, reader, order):
        for index in order:
            self.parts[index] = reader.read_byte_seq(self.parts[index])

    def value(self):
        return int.from_bytes(self.parts, "little")


def read_raw_packed_guid(read_byte):
    """Read an ObjectGuid mask followed by its nonzero bytes, low to high."""
    mask, guid = read_byte(), 0
    for index in range(8):
        if mask & (1 << index):
            guid |= read_byte() << (8 * index)
    return guid
