"""World of Warcraft 5.4.8 group loot roll packets."""

import struct

from wowcli.packet import PacketGuid


VOTE = 0x15C2
OPT_OUT = 0x06E0
START, UPDATE, WON, ALL_PASSED, COMPLETE = 0x0EAA, 0x1840, 0x0A3A, 0x0EBB, 0x101B
CHOICES = ("pass", "need", "greed", "disenchant")


def _masks(reader, *fields):
    for guid, index in fields:
        guid.masks(reader, (index,))


def _seqs(reader, *fields):
    for guid, index in fields:
        guid.seqs(reader, (index,))


def encode_vote(writer, loot_guid, slot, choice):
    body = struct.pack("<BB", slot, CHOICES.index(choice))
    guid = loot_guid.to_bytes(8, "little")
    mask = writer()
    for index in (7, 1, 2, 0, 6, 3, 4, 5):
        mask.bit(bool(guid[index]))
    return body + mask.flush() + bytes(guid[index] ^ 1 for index in (0, 2, 7, 3, 1, 5, 4, 6) if guid[index])


def decode_start(reader):
    loot = PacketGuid()
    reader.read_bits(3)
    zero_slot = reader.read_bit()
    reader.read_bit()
    loot.masks(reader, (3, 1, 7, 6, 2, 4, 5, 0))
    extra_byte = not reader.read_bit()
    reader.read_bits(2)
    loot.seqs(reader, (7,))
    property_id = reader.read_i32()
    loot.seqs(reader, (5,))
    map_id, suffix = reader.read_u32(), reader.read_u32()
    slot = 0 if zero_slot else reader.read_u8()
    loot.seqs(reader, (4, 0, 3, 2))
    reader.skip(4)
    entry, vote_mask, count = reader.read_u32(), reader.read_u8(), reader.read_u32()
    reader.read_u8()
    countdown = reader.read_u32()
    if extra_byte:
        reader.skip(1)
    loot.seqs(reader, (6,))
    display_id = reader.read_u32()
    loot.seqs(reader, (1,))
    return {
        "loot_guid": str(loot.value()), "slot": slot, "entry": entry, "count": count, "map_id": map_id,
        "vote_mask": vote_mask, "countdown_ms": countdown, "display_id": display_id,
        "random_property_id": property_id, "suffix_factor": suffix,
    }


def decode_update(reader):
    loot, player = PacketGuid(), PacketGuid()
    _masks(reader, (loot, 6), (player, 6), (loot, 5), (loot, 7))
    extra_byte = not reader.read_bit()
    _masks(reader, (player, 3), (player, 7), (loot, 4))
    zero_slot = reader.read_bit()
    _masks(reader, (loot, 0), (loot, 2), (player, 1), (player, 0))
    reader.read_bits(3)
    loot.masks(reader, (3,))
    reader.read_bit()
    player.masks(reader, (5,))
    reader.read_bits(3)
    _masks(reader, (player, 4), (player, 2), (loot, 1))
    _seqs(reader, (loot, 7), (player, 6), (loot, 0), (loot, 5), (loot, 3))
    slot = 0 if zero_slot else reader.read_u8()
    reader.skip(16)
    _seqs(reader, (loot, 1), (loot, 4), (player, 2), (loot, 2))
    entry = reader.read_u32()
    player.seqs(reader, (4,))
    number = reader.read_i32()
    if extra_byte:
        reader.skip(1)
    _seqs(reader, (loot, 6), (player, 1), (player, 0))
    choice = reader.read_u8()
    player.seqs(reader, (7,))
    count = reader.read_u32()
    player.seqs(reader, (5, 3))
    return dict(loot_guid=str(loot.value()), slot=slot, entry=entry, player_guid=str(player.value()),
                choice=_choice(choice), number=number, count=count)


def decode_won(reader):
    loot, player = PacketGuid(), PacketGuid()
    _masks(reader, (player, 0), (loot, 3))
    reader.read_bits(2)
    player.masks(reader, (3, 2, 6, 7))
    extra_byte = not reader.read_bit()
    _masks(reader, (loot, 7), (loot, 1), (player, 4), (player, 1), (loot, 4), (player, 5))
    reader.read_bits(3)
    loot.masks(reader, (0, 2))
    zero_slot = reader.read_bit()
    reader.read_bit()
    loot.masks(reader, (6, 5))
    reader.skip(8)
    _seqs(reader, (player, 2), (loot, 7))
    reader.read_i32()
    _seqs(reader, (player, 5), (loot, 3), (player, 7), (loot, 1), (loot, 2), (loot, 0), (player, 3))
    number = reader.read_i32()
    reader.read_u32()
    _seqs(reader, (loot, 6), (player, 1), (player, 4))
    choice = reader.read_u8()
    player.seqs(reader, (6,))
    slot = 0 if zero_slot else reader.read_u8()
    loot.seqs(reader, (4,))
    entry = reader.read_u32()
    _seqs(reader, (loot, 5), (player, 0))
    count = reader.read_u32()
    if extra_byte:
        reader.skip(1)
    return dict(loot_guid=str(loot.value()), slot=slot, entry=entry, winner_guid=str(player.value()),
                choice=_choice(choice), number=number, count=count)


def decode_all_passed(reader):
    loot = PacketGuid()
    zero_slot = reader.read_bit()
    extra_byte = not reader.read_bit()
    loot.masks(reader, (2, 4, 3, 1))
    reader.read_bit()
    reader.read_bits(5)
    loot.masks(reader, (6, 5, 7, 0))
    loot.seqs(reader, (6, 5, 0))
    reader.skip(4)
    loot.seqs(reader, (3, 2))
    if extra_byte:
        reader.skip(1)
    reader.skip(4)
    loot.seqs(reader, (1,))
    reader.skip(8)
    loot.seqs(reader, (4,))
    reader.skip(4)
    entry = reader.read_u32()
    slot = 0 if zero_slot else reader.read_u8()
    loot.seqs(reader, (7,))
    return dict(loot_guid=str(loot.value()), slot=slot, entry=entry)


def decode_complete(reader):
    loot = PacketGuid()
    loot.masks(reader, (6, 5, 2, 3, 7, 0, 1, 4))
    loot.seqs(reader, (1, 0, 2))
    slot = reader.read_u8()
    loot.seqs(reader, (7, 4, 6, 3, 5))
    return dict(loot_guid=str(loot.value()), slot=slot)


def _choice(value):
    return CHOICES[value] if value < len(CHOICES) else value


DECODERS = {
    START: decode_start, UPDATE: decode_update, WON: decode_won, ALL_PASSED: decode_all_passed,
    COMPLETE: decode_complete,
}
