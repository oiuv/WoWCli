"""Control bars shared by pets, charms and vehicles in build 18414."""

from typing import NamedTuple

from wowcli.gameplay.spell_costs import POWER_NAMES
from wowcli.packet import PacketGuid


SLOT_COUNT = 10
REQUEST_PET_INFO = 0x135B


def unit_vitals(unit, unit_start):
    """Read the displayed resource and raw unit slots without inferring missing updates."""
    if unit is None or unit.kind not in ("unit", "player"):
        return None
    power = unit.fields.get(unit_start + 0x017)
    return {
        "health": unit.fields.get(unit_start + 0x019), "max_health": unit.fields.get(unit_start + 0x01F),
        "display_power_type": power, "display_resource": POWER_NAMES.get(power),
        "power_slots": [unit.fields.get(unit_start + 0x01A + i) for i in range(5)],
        "max_power_slots": [unit.fields.get(unit_start + 0x020 + i) for i in range(5)],
    }


def _actions(reader, count):
    return tuple((value & 0xFFFFFF, value >> 24)
                 for value in (reader.read_u32() for _ in range(count)))


class ControlCooldown(NamedTuple):
    category_ms: int
    spell_id: int
    category_id: int
    spell_ms: int


class ControlBar(NamedTuple):
    owner: int
    buttons: tuple
    flags: int
    specialization_id: int = 0
    spells: tuple = ()
    cooldowns: tuple = ()
    reaction: int | None = None
    command: int | None = None


def refresh(world, guid, *, timeout=4.):
    """Request a new bar for the same unit. The caller must recheck control after pumping."""
    play = world.play
    before = play.control_bar
    world.send_packet(REQUEST_PET_INFO, b"")

    def updated():
        bar = play.control_bar
        return bar is not None and bar is not before and bar.owner == guid

    return play.control_bar if play._wait(updated, timeout) else None


def cooldown_filter(verb, args):
    if not args:
        return None
    if len(args) != 1 or not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF:
        raise ValueError(f"usage: {verb} [SPELL_ID]")
    return int(args[0])


def active_cooldowns(bar, spell_id):
    """Read timers as reported in a newly requested control bar."""
    active = []
    for row in bar.cooldowns:
        if not row.spell_id or (spell_id is not None and row.spell_id != spell_id):
            continue
        remaining = max(row.spell_ms, row.category_ms)
        if remaining:
            active.append({"spell_id": row.spell_id, "category": row.category_id or None,
                           "spell_remaining_ms": row.spell_ms, "category_remaining_ms": row.category_ms,
                           "remaining_ms": remaining})
    return sorted(active, key=lambda row: row["spell_id"])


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
    timers = tuple(ControlCooldown(reader.read_u32(), reader.read_u32(), reader.read_u16(), reader.read_u32())
                   for _ in range(cooldowns))
    guid.seqs(reader, (2,))
    learned = _actions(reader, spells)
    guid.seqs(reader, (7, 0, 3))
    reader.read_u16()  # Creature family.
    specialization_id = reader.read_u16()
    guid.seqs(reader, (1, 4, 6))
    reader.read_u32()  # Duration.
    guid.seqs(reader, (5,))
    reaction, command = reader.read_u8(), reader.read_u8()
    return ControlBar(guid.value(), buttons, reader.read_u16(), specialization_id, learned, timers, reaction, command)
