"""Control bars shared by pets, charms and vehicles in build 18414."""

from typing import NamedTuple

from wowcli.packet import PacketGuid


SLOT_COUNT = 10


def _actions(reader, count):
    return tuple((value & 0xFFFFFF, value >> 24)
                 for value in (reader.read_u32() for _ in range(count)))


class ControlBar(NamedTuple):
    owner: int
    buttons: tuple
    flags: int
    specialization_id: int = 0
    spells: tuple = ()


def decode_control_bar(reader):
    # Player::PetSpellInitialize / VehicleSpellInitialize share this layout.
    guid = PacketGuid()
    guid.masks(reader, (7, 4))
    history = reader.read_bits(21)
    spells = reader.read_bits(22)
    guid.masks(reader, (2,))
    cooldowns = reader.read_bits(20)
    guid.masks(reader, (5, 3, 6, 0, 1))
    if history:
        raise ValueError("unsupported history in the control action bar")
    if not any(guid.parts):
        if spells or cooldowns or reader.remaining() not in (8, 12):
            raise ValueError("invalid clear control action bar")
        return None
    if reader.remaining() != SLOT_COUNT * 4 + cooldowns * 14 + spells * 4 + sum(guid.parts) + 12:
        raise ValueError("invalid control action bar size")

    buttons = _actions(reader, SLOT_COUNT)
    reader.read_string(cooldowns * 14)
    guid.seqs(reader, (2,))
    learned = _actions(reader, spells)
    guid.seqs(reader, (7, 0, 3))
    reader.read_u16()  # Creature family.
    specialization_id = reader.read_u16()
    guid.seqs(reader, (1, 4, 6))
    reader.read_u32()  # Duration.
    guid.seqs(reader, (5,))
    reader.read_u16()  # React and command states.
    return ControlBar(guid.value(), buttons, reader.read_u16(), specialization_id, learned)
