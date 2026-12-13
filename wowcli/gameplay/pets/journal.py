"""Battle Pet Journal decoding for game client build 18414."""

import json
import struct

from wowcli.gameplay.pets.capture import quality_name
from wowcli.session import emit_data


CMSG_BATTLE_PET_REQUEST_JOURNAL = 0x0A23
CMSG_BATTLE_PET_SET_BATTLE_SLOT = 0x0163
SMSG_BATTLE_PET_JOURNAL = 0x1542
LOCK_ACQUIRED = 0x1A0F
LOCK_DENIED = 0x0203
LOCK_STATES = {LOCK_ACQUIRED: "acquired", LOCK_DENIED: "denied"}
COMMANDS = {"pet-journal", "pet-lineup", "pet-equip"}


def species_limit(flags):
    return 1 if flags & 0x40 else 3  # BATTLE_PET_FLAG_UNIQUE


def species_summary(catalog, species, pets):
    """Describe the journal copies of one species, independent of the wild pet's quality."""
    if species is None:
        return None
    try:
        flags = catalog.battle_pet_species_flags.get(species)
    except (OSError, ValueError):
        flags = None
    owned = [row for row in pets if row["species"] == species]
    best = max((pet["quality"] for pet in owned), default=None)
    limit = species_limit(flags) if flags is not None else None
    return {"owned": len(owned), "species_limit": limit,
            "remaining": max(0, limit - len(owned)) if limit is not None else None,
            "best_quality": best, "best_quality_name": quality_name(best) if best is not None else None}


def _read_pet_header(reader):
    guid = bytearray(8)
    has_flags = not reader.read_bit()
    guid[3] = reader.read_bit()
    guid[7] = reader.read_bit()
    name_length = reader.read_bits(7)
    reader.read_bit()  # Not account-bound
    for index in (0, 2, 6):
        guid[index] = reader.read_bit()
    reader.read_bit()  # Reserved
    guid[1] = reader.read_bit()
    guid[5] = reader.read_bit()
    has_breed = not reader.read_bit()
    guid[4] = reader.read_bit()
    has_quality = not reader.read_bit()
    return guid, name_length, has_flags, has_breed, has_quality


def _read_pet(reader, header):
    guid, name_length, has_flags, has_breed, has_quality = header
    quality = reader.read_u8() if has_quality else 0
    power = reader.read_u32()
    guid[7] = reader.read_byte_seq(guid[7])
    level = reader.read_u16()
    health = reader.read_u32()
    breed = reader.read_u16() if has_breed else 0
    species = reader.read_u32()
    guid[2] = reader.read_byte_seq(guid[2])
    flags = reader.read_u16() if has_flags else 0
    creature = reader.read_u32()
    display = reader.read_u32()
    speed = reader.read_u32()
    nickname = reader.read_string(name_length).decode("utf-8", errors="replace")
    for index in (6, 5):
        guid[index] = reader.read_byte_seq(guid[index])
    max_health = reader.read_u32()
    guid[4] = reader.read_byte_seq(guid[4])
    xp = reader.read_u16()
    for index in (0, 1, 3):
        guid[index] = reader.read_byte_seq(guid[index])
    return {
        "pet_id": int.from_bytes(guid, "little"),
        "species": species,
        "creature": creature,
        "display": display,
        "nickname": nickname,
        "level": level,
        "quality": quality,
        "breed": breed,
        "flags": flags,
        "health": health,
        "max_health": max_health,
        "power": power,
        "speed": speed,
        "xp": xp,
    }


def decode_journal(reader):
    """Decode the journal payload written by BattlePetMgr::SendBattlePetJournal."""
    headers = [_read_pet_header(reader) for _ in range(reader.read_bits(19))]
    reader.read_bit()  # Slots enabled
    slot_headers = []
    for _ in range(reader.read_bits(25)):
        unlocked = not reader.read_bit()
        reader.read_bits(3)  # Reserved, has index, fake
        guid = bytearray(8)
        for index in (0, 1, 7, 6, 4, 2, 5, 3):
            guid[index] = reader.read_bit()
        slot_headers.append((unlocked, guid))

    slots = []
    for unlocked, guid in slot_headers:
        for index in (5, 1, 7, 2, 3, 0, 4, 6):
            guid[index] = reader.read_byte_seq(guid[index])
        slots.append({
            "slot": reader.read_u8() + 1,
            "pet_id": int.from_bytes(guid, "little"),
            "unlocked": int(unlocked),
        })

    pets = [_read_pet(reader, header) for header in headers]
    reader.read_u16()  # Reserved trailer
    if reader.pos != len(reader.data):
        raise ValueError("unexpected bytes at end of battle pet journal")
    return pets, slots


def read(w, reader):
    w.battle_pet_journal_body = None
    w.send_packet(CMSG_BATTLE_PET_REQUEST_JOURNAL, b"")
    w.pump(5.0, stop_on=(SMSG_BATTLE_PET_JOURNAL,))
    if w.battle_pet_journal_body is None:
        w.emit("battle_pet_journal", status="timeout")
        raise SystemExit("pet-journal reply not received")
    try:
        return decode_journal(reader(w.battle_pet_journal_body))
    except (IndexError, struct.error, ValueError):
        w.emit("battle_pet_journal", status="invalid")
        raise SystemExit("could not decode pet-journal reply") from None


def require_editable(world):
    if world.wild_battle.active:
        raise ValueError("finish the active pet battle first")
    if getattr(world, "battle_pet_journal_lock", None) == "denied":
        raise ValueError("the realm denied access to edit the battle pet journal")


def _equip(world, reader, pack, slot, pet_id):
    require_editable(world)
    pets, slots = read(world, reader)
    by_slot = {row["slot"]: row["pet_id"] for row in slots if row["unlocked"]}
    if slot not in by_slot:
        raise ValueError("battle pet slot is not unlocked")
    pet = next((pet for pet in pets if pet["pet_id"] == pet_id), None)
    if pet is None:
        raise ValueError("battle pet is not in the journal")
    previous = by_slot[slot]
    source = next((key for key, value in by_slot.items() if value == pet_id), None)
    result = {"slot": slot, "pet_id": str(pet_id), "previous_pet_id": str(previous), "source_slot": source}
    if previous == pet_id:
        return dict(result, status="already_equipped", request_sent=False)

    try:
        flags = world.client_catalog.battle_pet_species_flags.get(pet["species"], 0)
    except (OSError, ValueError):
        flags = 0
    if flags & 0x80:  # BATTLE_PET_FLAG_COMPANION
        raise ValueError("this companion cannot take part in pet battles")
    require_editable(world)  # The journal request can pump a new lock notice.
    guid = pack(pet_id, (4, 6, 5, 7, 3, 1, 0, 2), (1, 3, 5, 0, 7, 6, 4, 2))
    world.send_packet(CMSG_BATTLE_PET_SET_BATTLE_SLOT, bytes([slot - 1]) + guid)
    _, slots = read(world, reader)
    current = {row["slot"]: row["pet_id"] for row in slots if row["unlocked"]}
    if current.get(slot) != pet_id or (source is not None and current.get(source) != previous):
        raise SystemExit("requested battle pet slot was not confirmed by the journal")
    return dict(result, status="equipped", request_sent=True)


def execute(w, reader, pack, verb, rest):
    if verb == "pet-equip":
        if len(rest) != 2:
            raise ValueError("usage: pet-equip SLOT PET_ID")
        emit_data(w, "pet_equipped", _equip(w, reader, pack, int(rest[0]), int(rest[1], 0)))
    elif rest:
        raise ValueError(f"{verb} does not take arguments")
    elif verb == "pet-lineup":
        pets, slots = read(w, reader)
        emit_data(w, "pet_lineup", {
            "journal_lock": w.battle_pet_journal_lock,
            "pets": [dict(pet, pet_id=str(pet["pet_id"]), quality_name=quality_name(pet["quality"]))
                     for pet in pets],
            "slots": [dict(slot, pet_id=str(slot["pet_id"])) for slot in slots],
        })
    else:
        pets, slots = read(w, reader)
        w.emit("battle_pet_journal", status="ok", pets=len(pets), slots=len(slots),
               journal_lock=w.battle_pet_journal_lock)
        for slot in slots:
            w.emit("battle_pet_slot", **slot)
        for pet in pets:
            pet["nickname"] = json.dumps(pet["nickname"], ensure_ascii=True)
            w.emit("battle_pet", quality_name=quality_name(pet["quality"]), **pet)
