"""Build 18414 void storage mutation packets."""

import struct

from wowcli.packet import PacketGuid


UNLOCK = 0x0444
TRANSFER = 0x1440
SWAP = 0x0655
TRANSFER_RESULT = 0x1C9E
TRANSFER_CHANGES = 0x14BA
SWAP_RESULT = 0x1EBF
MAX_TRANSFER = 9
_SWAP_MASKS = (
    (0, 6), (1, 4), (1, 7), (1, 3), (1, 2), (0, 4), (0, 2), (1, 0),
    (1, 1), (0, 7), (0, 1), (1, 6), (0, 3), (0, 5), (1, 5), (0, 0),
)
_SWAP_BYTES = (
    (0, 3), (0, 5), (1, 6), (0, 4), (1, 4), (0, 0), (1, 5), (1, 7),
    (0, 7), (0, 2), (0, 1), (1, 1), (1, 3), (0, 6), (1, 0), (1, 2),
)


def encode_transfer(writer_type, npc_guid, deposits, withdrawals):
    if len(deposits) > MAX_TRANSFER or len(withdrawals) > MAX_TRANSFER:
        raise ValueError("too many void storage items for one transfer")
    npc = npc_guid.to_bytes(8, "little")
    sources = [guid.to_bytes(8, "little") for guid in deposits]
    stored = [guid.to_bytes(8, "little") for guid in withdrawals]
    writer = writer_type()
    writer.bit(npc[7])
    writer.bit(npc[4])
    writer.bits(len(sources), 24)
    for item in sources:
        for index in (0, 3, 6, 5, 4, 2, 1, 7):
            writer.bit(item[index])
    writer.bits(len(stored), 24)
    for item in stored:
        for index in (4, 0, 5, 7, 6, 1, 2, 3):
            writer.bit(item[index])
    for index in (6, 0, 3, 1, 2, 5):
        writer.bit(npc[index])
    data = bytearray(writer.flush())
    for item in sources:
        data.extend(item[index] ^ 1 for index in (5, 6, 3, 4, 1, 7, 2, 0) if item[index])
    if npc[5]:
        data.append(npc[5] ^ 1)
    for item in stored:
        data.extend(item[index] ^ 1 for index in (0, 4, 1, 2, 6, 3, 7, 5) if item[index])
    data.extend(npc[index] ^ 1 for index in (1, 7, 4, 3, 2, 0, 6) if npc[index])
    return bytes(data)


def encode_swap(writer_type, npc_guid, item_id, destination):
    guids = npc_guid.to_bytes(8, "little"), item_id.to_bytes(8, "little")
    writer = writer_type()
    for guid, index in _SWAP_MASKS:
        writer.bit(guids[guid][index])
    return (struct.pack("<I", destination) + writer.flush()
            + bytes(guids[guid][index] ^ 1 for guid, index in _SWAP_BYTES if guids[guid][index]))


# Interleaved void item ID and creator GUID in SMSG_VOID_STORAGE_TRANSFER_CHANGES.
_DEPOSIT_MASKS = (
    (0, 0), (1, 6), (1, 4), (0, 3), (1, 3), (0, 5), (0, 7), (1, 0),
    (1, 5), (1, 7), (0, 6), (0, 4), (1, 1), (0, 1), (1, 2), (0, 2),
)


def decode_transfer_changes(reader):
    removed = [PacketGuid() for _ in range(reader.read_bits(4))]
    if len(removed) > MAX_TRANSFER:
        raise ValueError("too many void storage withdrawals")
    for item in removed:
        item.masks(reader, (1, 6, 7, 3, 2, 0, 4, 5))
    added = [(PacketGuid(), PacketGuid()) for _ in range(reader.read_bits(4))]
    if len(added) > MAX_TRANSFER:
        raise ValueError("too many void storage deposits")
    for pair in added:
        for which, index in _DEPOSIT_MASKS:
            pair[which].masks(reader, (index,))
    deposits = []
    for item, creator in added:
        slot = reader.read_u32()
        creator.seqs(reader, (5,))
        entry = reader.read_u32()
        creator.seqs(reader, (6, 3))
        suffix = reader.read_u32()
        creator.seqs(reader, (2,))
        item.seqs(reader, (5,))
        random_property = reader.read_i32()
        item.seqs(reader, (3,))
        creator.seqs(reader, (7, 4, 1))
        item.seqs(reader, (0, 4, 6))
        upgrade = reader.read_u32()
        item.seqs(reader, (1, 2))
        creator.seqs(reader, (0,))
        item.seqs(reader, (7,))
        deposits.append({"guid": str(item.value()), "entry": entry, "slot": slot, "upgrade_id": upgrade,
                         "creator_guid": str(creator.value()), "random_property_id": random_property,
                         "suffix_factor": suffix})
    for item in removed:
        item.seqs(reader, (7, 3, 1, 5, 4, 0, 6, 2))
    if reader.remaining():
        raise ValueError("unexpected void storage transfer data")
    return {"deposited": deposits, "withdrawn_guids": [str(item.value()) for item in removed]}


def decode_swap_result(reader):
    source, displaced = PacketGuid(), PacketGuid()
    reader.read_bit()
    source.masks(reader, (4, 1, 6, 0, 3, 7, 2, 5))
    reader.read_bit()
    displaced.masks(reader, (6, 0, 3, 2, 1, 5, 7, 4))
    has_displaced_slot, has_source_slot = not reader.read_bit(), not reader.read_bit()
    displaced.seqs(reader, (3, 7, 2, 5, 0, 1, 4, 6))
    source.seqs(reader, (0, 2, 7, 5, 6, 4, 3, 1))
    displaced_slot = reader.read_u32() if has_displaced_slot else None
    source_slot = reader.read_u32() if has_source_slot else None
    if reader.remaining():
        raise ValueError("unexpected void storage swap result data")
    return source.value(), source_slot, displaced.value(), displaced_slot
