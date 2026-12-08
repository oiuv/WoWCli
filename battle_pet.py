"""Battle Pet Journal decoding for game client build 18414."""

CMSG_BATTLE_PET_REQUEST_JOURNAL = 0x0A23
SMSG_BATTLE_PET_JOURNAL = 0x1542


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
