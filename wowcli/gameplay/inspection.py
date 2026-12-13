"""Inspect a nearby player and decode the realm's 18414 equipment and talent view."""

import math
import struct

from wowcli.gameplay.inventory import GEAR_NAMES
from wowcli.gameplay.talents import GLYPH_SLOTS
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


REQUEST, REPLY = 0x1259, 0x1842
INSPECT_RANGE = 28.0
MAX_ENCHANTMENTS = 13
MODIFIERS = ("reforge", "transmogrification", "upgrade", "battle_pet_species", "battle_pet_breed", "battle_pet_level")


def _item_header(reader):
    creator = PacketGuid()
    creator.masks(reader, (1,))
    has_suffix = bool(reader.read_bit())
    reader.read_bit()  # Reserved.
    creator.masks(reader, (3,))
    enchants = reader.read_bits(21)
    if enchants > MAX_ENCHANTMENTS:
        raise ValueError("invalid inspect enchantment count")
    creator.masks(reader, (2, 6, 4))
    has_property = bool(reader.read_bit())
    creator.masks(reader, (0, 5, 7))
    return creator, has_suffix, enchants, has_property


def _modifiers(reader):
    size, mask = reader.read_u32(), reader.read_u32()
    if mask >> len(MODIFIERS) or size != 4 + 4 * mask.bit_count():
        raise ValueError("invalid inspect modifier data")
    return {name: reader.read_u32() for index, name in enumerate(MODIFIERS) if mask & (1 << index)}


def _item(reader, header):
    creator, has_suffix, count, has_property = header
    random_property = reader.read_u16() if has_property else 0
    if random_property & 0x8000:
        random_property -= 0x10000
    creator.seqs(reader, (3,))
    modifiers = _modifiers(reader)
    enchants = [{"enchantment_id": reader.read_u32(), "slot": reader.read_u8()} for _ in range(count)]
    entry = reader.read_u32()
    creator.seqs(reader, (6, 4, 7, 2))
    suffix_factor = reader.read_i32() if has_suffix else 0
    creator.seqs(reader, (5,))
    slot = reader.read_u8()
    creator.seqs(reader, (0, 1))
    if slot >= len(GEAR_NAMES):
        raise ValueError("invalid inspected equipment slot")
    return {"slot": slot, "slot_name": GEAR_NAMES[slot], "entry": entry,
            "enchantments": enchants, "modifiers": modifiers, "random_property_id": random_property,
            "suffix_factor": suffix_factor, "creator_guid": str(creator.value()) if creator.value() else None}


def _guild(reader, guid):
    guid.seqs(reader, (6, 2, 5, 0))
    members = reader.read_u32()
    guid.seqs(reader, (4, 7))
    experience = reader.read_u64()
    guid.seqs(reader, (1,))
    level = reader.read_u32()
    guid.seqs(reader, (3,))
    return {"guid": str(guid.value()), "members": members, "experience": experience, "level": level}


def decode_reply(reader):
    target = PacketGuid()
    guild = PacketGuid() if reader.read_bit() else None
    target.masks(reader, (2,))
    if guild is not None:
        guild.masks(reader, (7, 0, 5, 3, 2, 4, 6, 1))
    target.masks(reader, (4, 3, 5, 7))
    slots = reader.read_bits(20)
    if slots > len(GEAR_NAMES):
        raise ValueError("invalid inspected slot count")
    target.masks(reader, (0,))
    headers = [_item_header(reader) for _ in range(slots)]
    glyph_count, talent_count = reader.read_bits(23), reader.read_bits(23)
    target.masks(reader, (6, 1))
    if glyph_count > GLYPH_SLOTS or (glyph_count + talent_count) * 2 > reader.remaining():
        raise ValueError("invalid inspected talent data size")

    target.seqs(reader, (1, 4, 2))
    equipment = [_item(reader, header) for header in headers]
    guild_info = _guild(reader, guild) if guild is not None else None
    target.seqs(reader, (5,))
    glyph_ids = [reader.read_u16() for _ in range(glyph_count)]
    target.seqs(reader, (0,))
    specialization_id = reader.read_u32()
    talent_ids = [reader.read_u16() for _ in range(talent_count)]
    target.seqs(reader, (7, 3, 6))
    if reader.remaining():
        raise ValueError("unexpected Inspect result trailer")
    return {"guid": str(target.value()), "equipment": equipment, "guild": guild_info,
            "specialization_id": specialization_id or None, "talent_ids": talent_ids, "glyph_ids": glyph_ids}


def _player_distance(world, obj):
    if obj is None or obj.kind != "player" or obj.guid == world.char_guid or world.pos is None:
        return None
    position = obj.position()
    return math.dist(world.pos, position) if position is not None else None


def resolve(world, target):
    guid = world.resolve_target(target)
    if guid is not None:
        return guid
    wanted = target.casefold()
    nearby = [obj.guid for obj in world.play.objs.values() if (distance := _player_distance(world, obj)) is not None
              and distance <= INSPECT_RANGE]
    world.social.resolve_names(world, nearby)
    return next((guid for guid in nearby if (world.social.names.get(guid) or "").casefold() == wanted), None)


def visible_player(world, args, verb):
    """Select self or a player in the current object set for public observations."""
    if len(args) > 1 or (args and "=" in args[0]):
        raise ValueError(f"usage: {verb} [NAME_OR_GUID]")
    if not world.char_guid:
        raise ValueError("wait for the character")
    if not args or args[0].casefold() in ("self", (world.char_name or "").casefold()):
        return world.char_guid
    guid = resolve(world, args[0])
    obj = world.play.objs.get(guid)
    if obj is None or obj.kind != "player":
        raise ValueError("choose a visible player by name or GUID")
    if guid != world.char_guid and guid not in world.social.names:
        # A party roster may already resolve a name before the query cache does.
        world.social.resolve_names(world, [guid])
        if world.play.objs.get(guid) is not obj:
            raise ValueError("the player is no longer visible")
    return guid


def _catalog_value(lookup, *args):
    try:
        return lookup(*args)
    except (OSError, ValueError, struct.error):
        return None


def describe(world, reply, class_id):
    catalog = world.client_catalog
    equipment = reply["equipment"]
    for item in equipment:
        record = _catalog_value(catalog.lookup, "item", item["entry"]) or {}
        item["name"] = record.get("name")
    choices = _catalog_value(catalog.talent_choices, class_id) or []
    by_id = {choice["talent_id"]: choice for choice in choices}
    glyphs = []
    for slot, glyph_id in enumerate(reply["glyph_ids"]):
        if not glyph_id:
            continue
        spell_id = _catalog_value(catalog.glyph_spell, glyph_id)
        spell = _catalog_value(catalog.lookup, "spell", spell_id) if spell_id else None
        glyphs.append({"slot": slot, "glyph_id": glyph_id, "spell_id": spell_id, "name": (spell or {}).get("name")})
    spec = reply["specialization_id"]
    return dict(reply, specialization_name=_catalog_value(catalog.specialization_name, spec) if spec else None,
                talents=[by_id.get(talent_id, {"talent_id": talent_id}) for talent_id in reply["talent_ids"]],
                glyphs=glyphs)


class Inspection:
    def __init__(self):
        self.pending = None
        self.reply = None

    def receive(self, reader):
        if self.pending is None:
            return
        result = decode_reply(reader)
        if result["guid"] == self.pending:
            self.reply = result

    def execute(self, world, encode_guid, class_field, args):
        if len(args) != 1:
            raise ValueError("usage: inspect PLAYER_NAME_OR_GUID")
        target = args[0]
        guid = resolve(world, target)
        obj = world.play.objs.get(guid)
        distance = _player_distance(world, obj)
        data = {"target": target}
        if distance is None:
            emit_data(world, "inspect_result", dict(data, status="unavailable"))
            return
        data.update(guid=str(guid), distance=round(distance, 2))
        if distance > INSPECT_RANGE:
            emit_data(world, "inspect_result", dict(data, status="out_of_range"))
            return
        self.pending = str(guid)
        self.reply = None
        try:
            world.send_packet(REQUEST, encode_guid(guid, (0, 3, 7, 2, 5, 1, 4, 6), (3, 5, 2, 4, 1, 6, 0, 7)))
            if not world.play._wait(lambda: self.reply is not None, 5.0):
                emit_data(world, "inspect_result", dict(data, status="unconfirmed"))
                return
        finally:
            self.pending = None
        world.social.resolve_names(world, [guid])
        class_id = (obj.u32(class_field) >> 8) & 0xFF
        data.update(describe(world, self.reply, class_id), status="inspected", class_id=class_id,
                    name=world.social.names.get(guid))
        emit_data(world, "inspect_result", data)
