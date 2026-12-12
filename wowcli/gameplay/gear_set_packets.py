"""Equipment manager packets for the 19 wearable slots in build 18414."""

from dataclasses import dataclass
import struct

from wowcli.gameplay.inventory import GEAR_NAMES
from wowcli.packet import PacketGuid


LOAD, ASSIGNED_ID = 0x18E2, 0x0006
SAVE, DELETE = 0x0669, 0x02E8
USE, USE_RESULT = 0x036E, 0x0A2B
MAX_SETS = 10
IGNORE = 1


@dataclass(frozen=True)
class GearSet:
    index: int
    guid: int
    name: str
    icon: str
    items: tuple[int, ...]


def decode_sets(reader):
    count = reader.read_bits(19)
    if count > MAX_SETS:
        raise ValueError("too many equipment sets")
    headers = []
    for _ in range(count):
        guid = PacketGuid()
        guid.masks(reader, (4,))
        items = [PacketGuid() for _ in GEAR_NAMES]
        for item in items:
            item.masks(reader, (3, 5, 7, 2, 6, 0, 4, 1))
        guid.masks(reader, (5,))
        icon_size = reader.read_bits(9)
        guid.masks(reader, (1, 7))
        name_size = reader.read_bits(8)
        guid.masks(reader, (3, 2, 6, 0))
        headers.append((guid, items, name_size, icon_size))

    sets = {}
    for guid, items, name_size, icon_size in headers:
        for item in items:
            item.seqs(reader, (2, 3, 7, 1, 6, 5, 0, 4))
        guid.seqs(reader, (7,))
        index = reader.read_u32()
        name = reader.read_string(name_size).decode("utf-8")
        guid.seqs(reader, (2, 6, 0, 3, 1, 5, 4))
        icon = reader.read_string(icon_size).decode("utf-8")
        if index >= MAX_SETS or index in sets or not guid.value():
            raise ValueError("invalid equipment set identity")
        sets[index] = GearSet(index, guid.value(), name, icon, tuple(item.value() for item in items))
    if reader.remaining():
        raise ValueError("unexpected equipment set data")
    return sets


def decode_id(reader):
    guid = PacketGuid()
    guid.masks(reader, (4, 1, 6, 2, 7, 0, 3, 5))
    index = reader.read_u32()
    guid.seqs(reader, (1, 3, 7, 4, 5, 0, 2, 6))
    if index >= MAX_SETS or not guid.value() or reader.remaining():
        raise ValueError("invalid equipment set ID")
    return index, guid.value()


def _masks(writer, parts, order):
    for index in order:
        writer.bit(parts[index])


def _seq(parts, order):
    return bytes(parts[index] ^ 1 for index in order if parts[index])


def encode_save(writer_type, gear):
    name, icon = gear.name.encode("utf-8"), gear.icon.encode("utf-8")
    if len(name) > 255 or len(icon) > 511 or len(gear.items) != len(GEAR_NAMES):
        raise ValueError("invalid equipment set size")
    guid = gear.guid.to_bytes(8, "little")
    items = [item.to_bytes(8, "little") for item in gear.items]
    writer = writer_type()
    for item in items:
        _masks(writer, item, (5, 0, 1, 4, 6, 3, 7, 2))
    _masks(writer, guid, (7, 1, 5, 2, 3, 0))
    writer.bits(len(name), 8)
    writer.bit(guid[6])
    writer.bits(len(icon), 9)
    writer.bit(guid[4])

    body = bytearray(struct.pack("<I", gear.index) + writer.flush())
    body.extend(_seq(guid, (4, 0)))
    for item in items:
        body.extend(_seq(item, (1, 0, 7, 3, 6, 2, 4, 5)))
    body.extend(icon + _seq(guid, (7, 2)) + name + _seq(guid, (6, 1, 5, 3)))
    return bytes(body)


def encode_use(writer_type, items, locations):
    if len(items) != len(GEAR_NAMES):
        raise ValueError("an equipment set must cover every wearable slot")
    writer = writer_type()
    body = bytearray()
    parts = []
    for item in items:
        bag, slot = locations[item] if item > IGNORE else (0, 255)
        body.extend((slot, bag))
        parts.append(item.to_bytes(8, "little"))
        _masks(writer, parts[-1], (3, 1, 7, 4, 5, 6, 0, 2))
    writer.bits(0, 2)  # No extra inventory overrides.
    body.extend(writer.flush())
    for item in parts:
        body.extend(_seq(item, (4, 7, 0, 3, 2, 5, 1, 6)))
    return bytes(body)


def encode_delete(packed, guid):
    return packed(guid, (4, 2, 6, 0, 5, 1, 7, 3), (2, 0, 1, 6, 3, 4, 5, 7))
