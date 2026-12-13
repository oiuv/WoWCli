"""Manage the 18414 Battle Pet Journal and summoned companions."""

import shlex
import struct

from wowcli.gameplay import item_use
from wowcli.gameplay.pets import families, journal
from wowcli.session import emit_data


USAGE = {
    "pet-rename": "PET_ID NAME",
    "pet-favorite": "PET_ID on|off",
    "pet-abilities": "PET_ID",
    "pet-ability": "PET_ID ABILITY_ID",
    "pet-companion": "",
    "pet-summon": "PET_ID",
    "pet-dismiss": "",
    "pet-cages": "",
    "pet-cage": "PET_ID confirm=1",
    "pet-uncage": "ITEM_GUID",
    "pet-release": "PET_ID confirm=1",
}
COMMANDS = USAGE.keys()
RENAME, SET_FLAGS, SUMMON, CAGE, RELEASE = 0x1887, 0x17AC, 0x1896, 0x1561, 0x18B6
FAVORITE = 0x01
RELEASABLE, NOT_CAGEABLE = 0x08, 0x10
CAGE_ITEM = 82800


def _masks(bits, guid, order):
    for index in order:
        bits.bit(bool(guid >> (index * 8) & 0xFF))


def rename_packet(writer, pack, guid, name):
    name = name.encode("utf-8")
    bits = writer()
    _masks(bits, guid, (5, 7, 3, 0, 6))
    bits.bits(len(name), 7)
    _masks(bits, guid, (2, 1))
    bits.bit(False)  # Declined names
    _masks(bits, guid, (4,))
    return bits.flush() + pack(guid, (), (3, 0, 6, 1, 5, 2, 4, 7)) + name


def flag_packet(writer, pack, guid, flag, enabled):
    bits = writer()
    _masks(bits, guid, (5, 2))
    bits.bits(3 if enabled else 0, 2)
    _masks(bits, guid, (1, 4, 6, 3, 7, 0))
    return struct.pack("<I", flag) + bits.flush() + pack(guid, (), (4, 0, 7, 3, 1, 6, 2, 5))


def _pet(pets, guid):
    pet = next((pet for pet in pets if pet["pet_id"] == guid), None)
    if pet is None:
        raise ValueError("battle pet is not in the journal")
    return pet


def _guid(text):
    value = int(text, 0)
    if not 0 < value <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("GUID must be a positive 64-bit integer")
    return value


def _record(world, species):
    try:
        pet = world.client_catalog.lookup("pet", species)
    except (OSError, ValueError) as exc:
        raise ValueError("valid 18414 BattlePetSpecies.db2 data is required") from exc
    if pet is None:
        raise ValueError(f"missing client data for battle pet species {species}")
    return pet


def _abilities(world, pet):
    try:
        choices = world.client_catalog.battle_pet_abilities.get(pet["species"], {})
        names = world.client_catalog.battle_pet_ability_names
    except (OSError, ValueError) as exc:
        raise ValueError("could not read 18414 battle pet ability data") from exc
    skills = families.skill_types(world.client_catalog)
    rows = []
    for slot, options in sorted(choices.items()):
        selected = 0
        if len(options) == 2 and pet["level"] >= options[1][1] and pet["flags"] & (0x10 << slot):
            selected = 1
        for tier, (ability, required) in enumerate(options):
            unlocked = pet["level"] >= required
            rows.append({"slot": slot + 1, "ability_id": ability, "name": names.get(ability),
                         "required_level": required, "unlocked": unlocked, "alternative": bool(tier),
                         "selected": unlocked and tier == selected, **families.skill(skills, ability)})
    return rows


def _companion(world, fields):
    critter_field, companion_field = fields
    player = world.play.me()
    if player is None:
        return {"status": "unconfirmed"}
    guid = player.u64(critter_field)
    if not guid:
        return {"status": "none"}
    companion = world.play.objs.get(guid)
    if companion is None:
        return {"status": "unconfirmed", "guid": str(guid)}
    pet_id = companion.u64(companion_field)
    if not pet_id:
        return {"status": "none"}
    return {"status": "summoned", "pet_id": str(pet_id), "guid": str(guid)}


def _set_companion(world, pack, fields, before, expected):
    current = before.get("pet_id")
    desired = str(expected) if expected is not None else None
    if before["status"] == "unconfirmed":
        return before
    if desired == current:
        return dict(before, status="already_summoned" if desired else "already_dismissed")
    guid = expected if expected is not None else int(current)
    world.send_packet(SUMMON, pack(guid, (3, 2, 5, 0, 7, 1, 6, 4), (6, 7, 3, 5, 0, 4, 1, 2)))

    def confirmed():
        state = _companion(world, fields)
        return state["status"] != "unconfirmed" and state.get("pet_id") == desired

    if world.play._wait(confirmed, 6.0):
        return dict(_companion(world, fields), status="summoned" if desired else "dismissed")
    return dict(_companion(world, fields), status="unconfirmed", requested_pet_id=desired)


def _cages(world):
    cages = []
    for bag, slot, guid, entry, _ in world.play.inventory():
        if entry != CAGE_ITEM:
            continue
        item = world.play.objs[guid]
        species, packed_breed, level = (item.item_modifier(i) for i in (3, 4, 5))
        row = {"item_guid": str(guid), "bag": bag, "slot": slot, "species": species, "level": level,
               "breed": None if packed_breed is None else packed_breed & 0xFFFFFF,
               "quality": None if packed_breed is None else packed_breed >> 24}
        cages.append(row)
    return cages


def _same_stats(left, right):
    return all(left[key] == right[key] for key in ("species", "level", "quality", "breed"))


def _remove(world, reader, pack, fields, slots, pet, verb):
    guid = pet["pet_id"]
    if any(row["pet_id"] == guid for row in slots):
        raise ValueError("switch the pet out of the battle lineup first")
    companion = _companion(world, fields)
    if companion["status"] == "unconfirmed" or companion.get("pet_id") == str(guid):
        raise ValueError("confirm the companion is dismissed before removing this pet")
    flags = _record(world, pet["species"])["flags"]
    result = {"pet_id": str(guid), "species": pet["species"]}
    if verb == "pet-release":
        if not flags & RELEASABLE:
            raise ValueError("this species cannot be released")
        world.send_packet(RELEASE, pack(guid, (3, 5, 6, 2, 4, 0, 7, 1), (4, 1, 5, 0, 7, 2, 3, 6)))
        updated, _ = journal.read(world, reader)
        status = "unconfirmed" if any(row["pet_id"] == guid for row in updated) else "released"
        return dict(result, status=status)

    if flags & NOT_CAGEABLE:
        raise ValueError("this species cannot be caged")
    before = {row["item_guid"] for row in _cages(world)}
    world.send_packet(CAGE, pack(guid, (5, 1, 4, 3, 0, 6, 2, 7), (5, 4, 2, 7, 1, 3, 6, 0)))
    updated, _ = journal.read(world, reader)

    def new_cages():
        return [row for row in _cages(world) if row["item_guid"] not in before and _same_stats(pet, row)]

    removed = not any(row["pet_id"] == guid for row in updated)
    if removed:
        world.play._wait(new_cages, 3.0)
    matches = new_cages()
    if removed and len(matches) == 1:
        return dict(result, status="caged", cage=matches[0])
    return dict(result, status="unconfirmed", removed_from_journal=removed, matching_cages=matches)


def _uncage(world, reader, item_guid):
    cage = next((row for row in _cages(world) if row["item_guid"] == str(item_guid)), None)
    if not cage or not cage["species"] or not cage["level"] or cage["breed"] is None:
        raise ValueError("select a loaded pet cage from pet-cages")
    pets, _ = journal.read(world, reader)
    known = {pet["pet_id"] for pet in pets}
    used = item_use.confirm(world, cage["bag"], cage["slot"], item_guid, CAGE_ITEM, timeout=10)
    updated, _ = journal.read(world, reader)
    matches = [pet for pet in updated if pet["pet_id"] not in known and _same_stats(pet, cage)]
    consumed = all(row["item_guid"] != str(item_guid) for row in _cages(world))
    result = {"cage": cage, "consumed": consumed, "action": used}
    if consumed and len(matches) == 1:
        return dict(result, status="uncaged", pet_id=str(matches[0]["pet_id"]))
    status = used["status"] if used["status"] in {"rejected", "cooldown"} else "unconfirmed"
    return dict(result, status=status, matching_pet_ids=[str(row["pet_id"]) for row in matches])


def _edit(world, reader, pack, writer, pet, verb, value):
    guid = pet["pet_id"]
    if verb == "pet-rename":
        if len(value.encode("utf-8")) > 16 or (value and not value.isprintable()):
            raise ValueError("nickname must be printable and at most 16 UTF-8 bytes")
        changed = pet["nickname"] != value
        if changed:
            world.send_packet(RENAME, rename_packet(writer, pack, guid, value))

        def matches(row):
            return row["nickname"] == value

        result = {"nickname": value}
    else:
        if verb == "pet-favorite":
            if value not in {"on", "off"}:
                raise ValueError("usage: pet-favorite PET_ID on|off")
            flag, enabled = FAVORITE, value == "on"
            result = {"favorite": enabled}
        else:
            ability = int(value)
            choice = next((row for row in _abilities(world, pet) if row["ability_id"] == ability), None)
            if not choice or not choice["unlocked"]:
                raise ValueError("ability is not unlocked for this pet. Run pet-abilities PET_ID.")
            flag, enabled = 0x10 << (choice["slot"] - 1), choice["alternative"]
            result = {"ability_id": ability, "slot": choice["slot"]}

        def matches(row):
            return bool(row["flags"] & flag) == enabled

        changed = not matches(pet)
        if changed:
            world.send_packet(SET_FLAGS, flag_packet(writer, pack, guid, flag, enabled))

    status = "unchanged"
    if changed:
        updated, _ = journal.read(world, reader)
        status = "updated" if any(row["pet_id"] == guid and matches(row) for row in updated) else "unconfirmed"
    return dict(result, status=status, pet_id=str(guid))


def execute(world, reader, pack, writer, fields, verb, line):
    args = shlex.split(line)[1:]
    usage = USAGE[verb]
    if len(args) != len(usage.split()):
        raise ValueError(f"usage: {verb} {usage}".rstrip())

    if verb == "pet-companion":
        emit_data(world, "pet_companion", _companion(world, fields))
        return
    if verb == "pet-cages":
        emit_data(world, "pet_cages", {"cages": _cages(world)})
        return
    if verb != "pet-abilities" and world.wild_battle.active:
        raise ValueError("finish the active pet battle first")

    if verb == "pet-dismiss":
        result = _set_companion(world, pack, fields, _companion(world, fields), None)
    elif verb == "pet-uncage":
        result = _uncage(world, reader, _guid(args[0]))
    else:
        pets, slots = journal.read(world, reader)
        pet = _pet(pets, _guid(args[0]))
        if verb == "pet-abilities":
            emit_data(world, "pet_abilities", {"pet_id": str(pet["pet_id"]), "species": pet["species"],
                                               "level": pet["level"], "abilities": _abilities(world, pet)})
            return
        if verb == "pet-summon":
            if not pet["health"]:
                raise ValueError("heal the battle pet before summoning it")
            result = _set_companion(world, pack, fields, _companion(world, fields), pet["pet_id"])
        elif verb in {"pet-cage", "pet-release"}:
            if args[1] != "confirm=1":
                raise ValueError(f"usage: {verb} {usage}")
            result = _remove(world, reader, pack, fields, slots, pet, verb)
        else:
            result = _edit(world, reader, pack, writer, pet, verb, args[1])
    event = "pet_companion" if verb in {"pet-summon", "pet-dismiss"} else "pet_collection_result"
    emit_data(world, event, dict(result, command=verb))
