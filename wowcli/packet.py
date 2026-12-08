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
