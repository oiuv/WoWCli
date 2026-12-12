"""Class talent choices and server-confirmed selections for build 18414."""

from __future__ import annotations

from dataclasses import dataclass
import struct

from wowcli.gameplay import talent_changes
from wowcli.session import emit_data


COMMANDS = {"talents", "talent-learn", "talent-unlearn"}
UNLEARN_SPELLS = (127650, 127649, 113873)
SMSG_TALENTS_INFO = 0x0A9B
CMSG_LEARN_TALENT = 0x02A7
GLYPH_SLOTS = 6


@dataclass(frozen=True)
class TalentGroup:
    specialization_id: int
    talent_ids: tuple[int, ...]
    glyph_ids: tuple[int, ...]


@dataclass(frozen=True)
class TalentLayout:
    active_group: int | None
    groups: tuple[TalentGroup, ...]

    @property
    def selected(self):
        return self.groups[self.active_group].talent_ids if self.active_group is not None else ()


def parse_talents(body, reader):
    """Decode Player::BuildPlayerTalentsInfoData."""
    packet = reader(body)
    active = packet.read_u8()
    group_count = packet.read_bits(19)
    if group_count > 2 or active >= max(1, group_count):
        raise ValueError("invalid talent group")
    counts = [packet.read_bits(23) for _ in range(group_count)]
    pos = packet.pos
    if len(body) != pos + group_count * (GLYPH_SLOTS * 2 + 4) + sum(counts) * 2:
        raise ValueError("invalid talent group payload size")

    groups = []
    for count in counts:
        glyphs = struct.unpack_from(f"<{GLYPH_SLOTS}H", body, pos)
        pos += GLYPH_SLOTS * 2
        ids = struct.unpack_from(f"<{count}H", body, pos)
        pos += count * 2
        specialization_id, = struct.unpack_from("<I", body, pos)
        pos += 4
        groups.append(TalentGroup(specialization_id, ids, glyphs))
    return TalentLayout(active if groups else None, tuple(groups))


def learn_packet(writer, talent_id):
    packet = writer()
    packet.bits(1, 23)
    return packet.flush() + struct.pack("<H", talent_id)


def snapshot(layout, choices, specialization_names, unlocked_tiers):
    selected = set(layout.selected)
    marked_choices = None
    if choices is not None:
        occupied = {choice["tier"] for choice in choices if choice["talent_id"] in selected}
        marked_choices = []
        for choice in choices:
            if choice["talent_id"] in selected:
                status = "selected"
            elif choice["tier"] > unlocked_tiers:
                status = "locked"
            elif choice["tier"] in occupied:
                status = "tier_occupied"
            else:
                status = "available"
            marked_choices.append(dict(choice, status=status))
    return {
        "active_group": layout.active_group,
        "unlocked_tiers": unlocked_tiers,
        "groups": [
            {"specialization_id": group.specialization_id or None,
             "specialization_name": specialization_names.get(group.specialization_id),
             "selected_talent_ids": list(group.talent_ids), "glyph_ids": list(group.glyph_ids)}
            for group in layout.groups
        ],
        "choices": marked_choices,
    }


def _unlearn(world, layout, level, talent_id, confirm):
    result = {"talent_id": talent_id, "group": layout.active_group}
    if talent_id not in layout.selected:
        return dict(result, status="not_selected")
    if not world.play.spellbook_seen:
        raise ValueError("wait for the character's spellbook")
    result.update(talent_changes.removal_cost(world, level, UNLEARN_SPELLS))
    if confirm and result["status"] == "confirmation_required":
        expected = set(layout.selected) - {talent_id}
        result.update(talent_changes.cast(world, result["spell_id"], talent_id,
                                          lambda group: set(group.talent_ids) == expected,
                                          "unlearned", result["material"]))
    return result


def execute(world, writer, tiers_field, level_field, command, args):
    if command == "talents" and args:
        raise ValueError("usage: talents")
    if command == "talent-learn" and len(args) != 1:
        raise ValueError("usage: talent-learn TALENT_ID")
    if command == "talent-unlearn" and (not args or list(args[1:]) not in ([], ["confirm=1"])):
        raise ValueError("usage: talent-unlearn TALENT_ID [confirm=1]")

    player = world.play.me()
    layout = world.play.talent_layout
    if player is None or layout is None:
        raise ValueError("talent state has not arrived from the realm")

    if command != "talents":
        talent_id = int(args[0])
        if not 0 < talent_id <= 0xFFFF:
            raise ValueError("talent ID must be between 1 and 65535")
        group = layout.active_group
        if group is None:
            raise ValueError("the realm has not set an active talent group")
        if command == "talent-unlearn":
            result = _unlearn(world, layout, player.u32(level_field), talent_id, len(args) == 2)
            emit_data(world, "talent_unlearn", result)
            return

    catalog = world.client_catalog
    try:
        choices = catalog.talent_choices(world.play.char_class)
    except FileNotFoundError:
        choices = None
    unlocked = player.u32(tiers_field)

    if command == "talents":
        names = {}
        for group in layout.groups:
            if group.specialization_id:
                names[group.specialization_id] = catalog.specialization_name(group.specialization_id)
        emit_data(world, "talents", snapshot(layout, choices, names, unlocked))
        return

    if talent_id in layout.selected:
        emit_data(world, "talent_learn", {
            "talent_id": talent_id, "group": group, "status": "already_selected",
        })
        return

    if choices is None:
        raise ValueError("Talent.dbc is required to check the class and tier of a talent")
    choice = next((row for row in choices if row["talent_id"] == talent_id), None)
    if choice is None:
        raise ValueError(f"talent {talent_id} is unavailable to this class")
    if choice["tier"] > unlocked:
        raise ValueError(f"talent {talent_id} requires unlocking tier {choice['tier']}")
    if any(row["tier"] == choice["tier"] and row["talent_id"] in layout.selected for row in choices):
        raise ValueError(f"tier {choice['tier']} already has a selected talent")

    def confirmed():
        current = world.play.talent_layout
        return group < len(current.groups) and talent_id in current.groups[group].talent_ids

    world.send_packet(CMSG_LEARN_TALENT, learn_packet(writer, talent_id))
    learned = world.play._wait(confirmed, 8.0)
    emit_data(world, "talent_learn", {
        "talent_id": talent_id, "group": group, "status": "learned" if learned else "unconfirmed",
    })
