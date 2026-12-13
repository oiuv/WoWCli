"""Helpers for packed 5.4.8 packet fields."""

import struct


class BitWriter:
    """Write bits most significant first. Flush pads the last byte with zeroes."""

    def __init__(self):
        self.buf = bytearray()
        self.cur = 0
        self.pos = 8

    def bit(self, value):
        self.pos -= 1
        if value:
            self.cur |= 1 << self.pos
        if self.pos == 0:
            self.buf.append(self.cur)
            self.cur = 0
            self.pos = 8

    def bits(self, value, count):
        for i in range(count - 1, -1, -1):
            self.bit((value >> i) & 1)

    def flush(self):
        if self.pos != 8:
            self.buf.append(self.cur)
            self.cur = 0
            self.pos = 8
        return bytes(self.buf)


def packed_guid(guid, mask_order, byte_order):
    return guid_mask_bits(guid, mask_order) + guid_byte_seq(guid, byte_order)


def guid_mask_bits(guid, mask_order, extra_bits=None):
    """Like BitWriter-driven packed_guid(), but lets extra (value, nbits) fields
    share the same bit-flush as the guid mask (several CMSG group packets pack
    a length or a flag into the same run of bits as the guid mask, e.g.
    CMSG_GROUP_UNINVITE_GUID's reasonLen)."""
    bw = BitWriter()
    b = guid.to_bytes(8, "little")
    for off in mask_order:
        bw.bit(b[off] != 0)
    if extra_bits:
        for value, nbits in extra_bits:
            bw.bits(value, nbits)
    return bw.flush()


def guid_byte_seq(guid, byte_order):
    b = guid.to_bytes(8, "little")
    out = bytearray()
    for off in byte_order:
        if b[off]:
            out.append(b[off] ^ 1)
    return bytes(out)


def player_guid(counter):
    """Add the player type bits to a character counter."""
    return (0x070 << 52) | (int(counter) & 0xFFFFFFFFFFFF)


class ByteReader:
    """Mirror of the server's ByteBuffer read side.

    WriteByteSeq only emits a byte when the value is non-zero, so a packet's
    field offsets are data-dependent. Decoding therefore has to replay the
    writer's exact sequence, reading a seq byte only when the corresponding
    guid byte was non-zero (the mask bit read earlier tells us that).
    """

    def __init__(self, data):
        self.data = data
        self.pos = 0
        self.bitpos = 8
        self.curbit = 0

    def _reset_bits(self):
        # Mirror ByteBuffer::ResetBitPos: a raw read discards pending bits.
        self.bitpos = 8
        self.curbit = 0

    def read_u8(self):
        self._reset_bits()
        b = self.data[self.pos]
        self.pos += 1
        return b

    def read_u32(self):
        self._reset_bits()
        v = struct.unpack_from("<I", self.data, self.pos)[0]
        self.pos += 4
        return v

    def read_bit(self):
        self.bitpos += 1
        if self.bitpos > 7:
            self.curbit = self.data[self.pos]
            self.pos += 1
            self.bitpos = 0
        return (self.curbit >> (7 - self.bitpos)) & 1

    def read_byte_seq(self, nonzero):
        """A present GUID byte is XORed with 1 on the wire. Absent bytes consume no data."""
        return (self.read_u8() ^ 1) if nonzero else 0

    def read_bits(self, count):
        v = 0
        for _ in range(count):
            v = (v << 1) | self.read_bit()
        return v

    def read_string(self, length):
        """Byte-aligned, non-null-terminated string (ByteBuffer::ReadString);
        the first call after a run of bits mirrors FlushBits by realigning."""
        self._reset_bits()
        s = bytes(self.data[self.pos:self.pos + length])
        self.pos += length
        return s

    def read_f32(self):
        self._reset_bits()
        v = struct.unpack_from("<f", self.data, self.pos)[0]
        self.pos += 4
        return v

    def read_i32(self):
        self._reset_bits()
        v = struct.unpack_from("<i", self.data, self.pos)[0]
        self.pos += 4
        return v

    def read_u16(self):
        self._reset_bits()
        v = struct.unpack_from("<H", self.data, self.pos)[0]
        self.pos += 2
        return v

    def read_u64(self):
        self._reset_bits()
        v = struct.unpack_from("<Q", self.data, self.pos)[0]
        self.pos += 8
        return v

    def read_cstr(self):
        self._reset_bits()
        end = self.data.index(b"\x00", self.pos)
        s = bytes(self.data[self.pos:end])
        self.pos = end + 1
        return s

    def skip(self, n):
        self._reset_bits()
        self.pos += n

    def remaining(self):
        return len(self.data) - self.pos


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
