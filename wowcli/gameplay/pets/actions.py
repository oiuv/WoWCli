"""Inspect the spellbook of the current combat pet using a fresh control bar."""

import struct

from wowcli.gameplay import spellbook
from wowcli.session import emit_data


COMMANDS = {"pet-spells", "pet-autocast"}
SET_AUTOCAST = 0x06F0
REQUEST_PET_INFO = 0x135B
PASSIVE, DISABLED, ENABLED = 0x01, 0x81, 0xC1
SPELL_TYPES = {PASSIVE, DISABLED, ENABLED}


def refresh(world, fields):
    play = world.play
    pet = world.hunter_pets.active(world, fields)
    if pet["status"] != "active":
        return ("no_pet" if pet["status"] == "none" else "unconfirmed"), pet, None
    guid = int(pet["guid"])
    if play.vehicle or play.controlled_guid() != guid:
        return "not_controlled", pet, None
    before = play.control_bar
    world.send_packet(REQUEST_PET_INFO, b"")

    def updated():
        bar = play.control_bar
        return bar is not None and bar is not before and bar.owner == guid

    received = play._wait(updated, 4.0)
    pet = world.hunter_pets.active(world, fields)
    if (not received or pet.get("guid") != str(guid) or pet["status"] != "active"
            or play.vehicle or play.controlled_guid() != guid):
        return "unconfirmed", pet, None
    return "ok", pet, play.control_bar


def describe(world, bar, query):
    slots = {}
    for slot, (action, kind) in enumerate(bar.buttons, 1):
        if action and kind in SPELL_TYPES:
            slots.setdefault(action, []).append(slot)
    by_id = int(query) if query.isdecimal() else None
    rows = []
    for spell, kind in sorted(bar.spells):
        if not spell or (by_id is not None and spell != by_id):
            continue
        row = spellbook.describe_spell(world, spell, slots.get(spell, []))
        if by_id is None and query.casefold() not in (row["name"] or "").casefold():
            continue
        row["autocast"] = {ENABLED: True, DISABLED: False}.get(kind)
        rows.append(row)
    return rows


def _autocast_matches(bar, spell, wanted):
    return (dict(bar.spells).get(spell) == wanted and
            all(kind == wanted for action, kind in bar.buttons if action == spell and kind in SPELL_TYPES))


def autocast(world, fields, pack, args):
    if (len(args) != 2 or args[1] not in ("on", "off") or not args[0].isdecimal()
            or not 0 < int(args[0]) <= 0xFFFFFF):
        raise ValueError("usage: pet-autocast SPELL_ID on|off")
    spell, enable = int(args[0]), args[1] == "on"
    status, pet, bar = refresh(world, fields)
    result = {"spell_id": spell, "requested": enable, "pet_id": pet.get("pet_id"), "pet_guid": pet.get("guid")}
    if status != "ok":
        return dict(result, status=status)
    current = dict(bar.spells).get(spell)
    if current not in (ENABLED, DISABLED):
        return dict(result, status="unknown_spell" if current is None else "not_toggleable")
    result["previous"] = current == ENABLED
    wanted = ENABLED if enable else DISABLED
    if _autocast_matches(bar, spell, wanted):
        return dict(result, status="unchanged", autocast=enable)

    packed = pack(bar.owner, (0, 4, 2, 6, 1, 5, 3, 7), (5, 0, 4, 1, 7, 2, 3, 6))
    # The state bit immediately follows all eight GUID mask bits.
    packet = struct.pack("<I", spell) + packed[:1] + bytes([0x80 if enable else 0]) + packed[1:]
    world.send_packet(SET_AUTOCAST, packet)
    _, _, after = refresh(world, fields)
    if not after or after.owner != bar.owner:
        return dict(result, status="unconfirmed", autocast=None)
    value = {ENABLED: True, DISABLED: False}.get(dict(after.spells).get(spell))
    status = "changed" if _autocast_matches(after, spell, wanted) else "unconfirmed"
    return dict(result, status=status, autocast=value)


def execute(world, fields, pack, verb, args):
    if verb == "pet-autocast":
        emit_data(world, "pet_autocast", autocast(world, fields, pack, args))
        return
    status, pet, bar = refresh(world, fields)
    query = " ".join(args)
    spells = describe(world, bar, query) if bar else []
    emit_data(world, "pet_spells", {"status": status, "pet": pet, "spells": spells, "query": query})
