"""Inspect the spellbook of the current combat pet using a fresh control bar."""

from wowcli.gameplay import spellbook
from wowcli.session import emit_data


COMMANDS = {"pet-spells"}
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


def execute(world, fields, args):
    status, pet, bar = refresh(world, fields)
    query = " ".join(args)
    spells = describe(world, bar, query) if bar else []
    emit_data(world, "pet_spells", {"status": status, "pet": pet, "spells": spells, "query": query})
