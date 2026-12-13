"""Decode build 18414 threat list snapshots and incremental removals."""

from typing import NamedTuple, Optional

from wowcli.packet import PacketGuid


HIGHEST = 0x14AE
UPDATE = 0x0632
CLEAR = 0x180B
REMOVE = 0x1960
OPCODES = {HIGHEST, UPDATE, CLEAR, REMOVE}


class Update(NamedTuple):
    owner: int
    victim: int = 0
    values: Optional[dict] = None
    removed: int = 0


def _members(reader, order):
    count = reader.read_bits(21)
    # At minimum one mask byte and a uint32 per entry.
    if not count or count * 5 > reader.remaining():
        raise ValueError("invalid threat list size")
    members = [PacketGuid() for _ in range(count)]
    for guid in members:
        guid.masks(reader, order)
    return members


def _list(reader):
    owner = PacketGuid()
    owner.masks(reader, (5, 6, 1, 3, 7, 0, 4))
    members = _members(reader, (2, 3, 6, 5, 1, 4, 0, 7))
    owner.masks(reader, (2,))
    values = {}
    for guid in members:
        guid.seqs(reader, (6, 7, 0, 1, 2, 5, 3, 4))
        values[guid.value()] = reader.read_u32()
    owner.seqs(reader, (1, 4, 2, 3, 5, 6, 0, 7))
    return Update(owner.value(), values=values)


def _highest(reader):
    owner, victim = PacketGuid(), PacketGuid()
    victim.masks(reader, (3, 0))
    owner.masks(reader, (3, 6, 1))
    victim.masks(reader, (5, 1, 6))
    owner.masks(reader, (2, 5))
    victim.masks(reader, (7, 4))
    owner.masks(reader, (4,))
    members = _members(reader, (6, 1, 0, 2, 7, 4, 3, 5))
    owner.masks(reader, (7, 0))
    victim.masks(reader, (2,))
    owner.seqs(reader, (4,))
    values = {}
    for guid in members:
        guid.seqs(reader, (6,))
        amount = reader.read_u32()
        guid.seqs(reader, (4, 0, 3, 5, 2, 1, 7))
        values[guid.value()] = amount
    victim.seqs(reader, (3,))
    owner.seqs(reader, (5,))
    victim.seqs(reader, (2,))
    owner.seqs(reader, (1, 0, 2))
    victim.seqs(reader, (6, 1))
    owner.seqs(reader, (7,))
    victim.seqs(reader, (0, 4, 7))
    owner.seqs(reader, (3, 6))
    victim.seqs(reader, (5,))
    return Update(owner.value(), victim.value(), values)


def _remove(reader):
    owner, member = PacketGuid(), PacketGuid()
    owner.masks(reader, (0, 1, 5))
    member.masks(reader, (4, 0))
    owner.masks(reader, (4, 6))
    member.masks(reader, (7, 6, 3))
    owner.masks(reader, (2,))
    member.masks(reader, (1,))
    owner.masks(reader, (3, 7))
    member.masks(reader, (5, 2))
    member.seqs(reader, (3, 0, 2))
    owner.seqs(reader, (5, 4, 7, 3, 0))
    member.seqs(reader, (4,))
    owner.seqs(reader, (1,))
    member.seqs(reader, (1,))
    owner.seqs(reader, (6,))
    member.seqs(reader, (7, 6))
    owner.seqs(reader, (2,))
    member.seqs(reader, (5,))
    return Update(owner.value(), removed=member.value())


def decode(opcode, reader):
    if opcode == HIGHEST:
        update = _highest(reader)
    elif opcode == UPDATE:
        update = _list(reader)
    elif opcode == REMOVE:
        update = _remove(reader)
    elif opcode == CLEAR:
        owner = PacketGuid()
        owner.masks(reader, (6, 7, 4, 5, 2, 1, 0, 3))
        owner.seqs(reader, (7, 0, 4, 3, 2, 1, 6, 5))
        update = Update(owner.value())
    else:
        raise ValueError("unexpected threat opcode")
    if (reader.remaining() or not update.owner or (opcode == REMOVE and not update.removed)
            or (opcode == HIGHEST and not update.victim) or (update.values and 0 in update.values)):
        raise ValueError("invalid threat update")
    return update
