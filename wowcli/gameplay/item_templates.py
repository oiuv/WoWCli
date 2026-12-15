"""Realm item templates from the build 18414 Item-sparse hotfix reply."""

from dataclasses import dataclass

from wowcli.gameplay import dialogue_text
from wowcli.gameplay.loot_packets import ITEM_SPARSE_HASH


ITEM_BASE_HASH = 1344507586


@dataclass(frozen=True)
class ItemTemplate:
    name: str
    colors: tuple[int, int, int]
    bonus: int
    gem_properties: int
    stats: tuple[tuple[int, int], ...] = ()
    quality: int = 0
    flags2: int = 0
    price_variance: float = 0
    price_random: float = 0
    buy_count: int = 0
    sell_price: int = 0
    inventory_type: int = 0
    item_level: int = 0
    random_property: int = 0
    random_suffix: int = 0
    flags: int = 0
    stack_size: int = 0
    use_spells: tuple[int, ...] = ()
    class_mask: int = 0
    race_mask: int = 0
    required_level: int = 0
    required_skill: int = 0
    required_skill_rank: int = 0
    required_spell: int = 0
    required_faction: int = 0
    required_reputation: int = 0
    max_count: int = 0
    container_slots: int = 0
    bonding: int = 0
    description: str = ""
    first_page: int = 0
    start_quest: int = 0
    zone_id: int = 0
    map_id: int = 0
    holiday_id: int = 0
    item_set_id: int = 0
    limit_category_id: int = 0
    bag_family: int = 0
    lock_id: int = 0

    @property
    def has_stats(self):
        return bool(self.random_property or self.random_suffix or any(value for _, value in self.stats))


@dataclass(frozen=True)
class ItemAppearance:
    item_class: int
    subclass: int
    display_id: int


def decode_appearance(reader):
    entry, _timestamp, table_hash, length = (reader.read_u32() for _ in range(4))
    if table_hash != ITEM_BASE_HASH:
        return None
    if length != 32 or length != reader.remaining() or reader.read_u32() != entry:
        raise ValueError("invalid Item hotfix record")
    item_class, subclass = reader.read_u32(), reader.read_u32()
    reader.skip(8)  # Sound override and material.
    return entry, ItemAppearance(item_class, subclass, reader.read_u32())


def decode_template(reader):
    entry, _timestamp, table_hash, length = (reader.read_u32() for _ in range(4))
    if table_hash != ITEM_SPARSE_HASH:
        return None
    if length != reader.remaining() or reader.read_u32() != entry:
        raise ValueError("invalid Item-sparse hotfix record")
    quality = reader.read_u32()
    flags = reader.read_u32()
    flags2 = reader.read_u32()
    reader.skip(4)  # Flags3.
    price_variance, price_random = reader.read_f32(), reader.read_f32()
    buy_count = reader.read_u32()
    reader.skip(4)  # Buy price.
    sell_price, inventory_type = reader.read_u32(), reader.read_u32()
    class_mask, race_mask = reader.read_i32(), reader.read_i32()
    item_level, required_level = reader.read_u32(), reader.read_u32()
    skill, skill_rank, required_spell = (reader.read_u32() for _ in range(3))
    reader.skip(8)  # Honor rank and city rank.
    faction, reputation = reader.read_u32(), reader.read_u32()
    max_count, stack_size = reader.read_i32(), reader.read_i32()
    container_slots = reader.read_u32()
    stat_types = tuple(reader.read_u32() for _ in range(10))
    stat_values = tuple(reader.read_i32() for _ in range(10))
    stats = tuple((kind, value) for kind, value in zip(stat_types, stat_values) if kind or value)
    reader.skip(24 * 4)  # Stat allocation through RangedModRange.
    spell_ids = tuple(reader.read_i32() for _ in range(5))
    spell_triggers = tuple(reader.read_u32() for _ in range(5))
    use_spells = tuple(spell for spell, trigger in zip(spell_ids, spell_triggers) if spell > 0 and trigger in (0, 5))
    reader.skip(20 * 4)  # Spell charges, cooldowns and categories.
    bonding = reader.read_u32()
    strings = []
    for _ in range(5):
        size = reader.read_u16()
        value = reader.read_string(size)
        if size and reader.read_u8() != 0:
            raise ValueError("invalid Item-sparse hotfix string")
        strings.append(value)
    first_page = reader.read_u32()
    reader.skip(8)  # LanguageID and PageMaterial.
    start_quest = reader.read_u32()
    lock_id = reader.read_u32()
    reader.skip(8)  # Material and Sheath.
    random_property, random_suffix = reader.read_i32(), reader.read_i32()
    item_set_id = reader.read_u32()
    zone_id, map_id = reader.read_u32(), reader.read_u32()
    bag_family = reader.read_u32()
    reader.skip(4)  # TotemCategory.
    colors = tuple(reader.read_u32() for _ in range(3))
    reader.skip(3 * 4)  # Socket content fields.
    bonus, gem_properties = reader.read_u32(), reader.read_u32()
    if reader.remaining() != 7 * 4:
        raise ValueError("unexpected Item-sparse hotfix layout")
    reader.skip(8)  # ArmorDamageModifier and Duration.
    limit_category_id = reader.read_u32()
    holiday_id = reader.read_u32()
    reader.skip(12)  # StatScalingFactor and currency substitution ID and count.
    return entry, ItemTemplate(strings[0].decode("utf-8", errors="replace"), colors, bonus, gem_properties, stats,
                               quality, flags2, price_variance, price_random, buy_count, sell_price, inventory_type,
                               item_level, random_property, random_suffix, flags, stack_size, use_spells,
                               class_mask=class_mask, race_mask=race_mask, required_level=required_level,
                               required_skill=skill, required_skill_rank=skill_rank, required_spell=required_spell,
                               required_faction=faction, required_reputation=reputation, max_count=max_count,
                               container_slots=container_slots, bonding=bonding,
                               description=strings[4].decode("utf-8", errors="replace"),
                               first_page=first_page, start_quest=start_quest,
                               zone_id=zone_id, map_id=map_id, holiday_id=holiday_id, item_set_id=item_set_id,
                               limit_category_id=limit_category_id, bag_family=bag_family, lock_id=lock_id)


class ItemTemplates:
    def __init__(self):
        self.records = {}
        self.appearances = {}

    def receive(self, reader):
        preview = reader.read_u32(), reader.read_u32(), reader.read_u32()
        reader.pos -= 12
        if preview[2] == ITEM_SPARSE_HASH:
            entry, template = decode_template(reader)
            self.records[entry] = template
        elif preview[2] == ITEM_BASE_HASH:
            entry, appearance = decode_appearance(reader)
            self.appearances[entry] = appearance

    def fetch(self, world, writer_type, items, *, appearance=False, allow_missing=False, timeout=5.0):
        items = {entry: guid for guid, entry in items}
        targets = [(ITEM_SPARSE_HASH, self.records)]
        if appearance:
            targets.append((ITEM_BASE_HASH, self.appearances))
        for hash_, records in targets:
            missing = [(guid, entry) for entry, guid in items.items() if entry not in records]
            for start in range(0, len(missing), 64):
                body = dialogue_text.encode_hotfix_records(writer_type, missing[start:start + 64], hash_)
                world.send_packet(dialogue_text.REQUEST_HOTFIX, body)
        if any(items.keys() - records.keys() for _, records in targets):
            world.play._wait(lambda: all(items.keys() <= records.keys() for _, records in targets), timeout)
            missing = set().union(*(items.keys() - records.keys() for _, records in targets))
            if missing and not allow_missing:
                entries = ", ".join(str(entry) for entry in sorted(missing))
                raise ValueError(f"server item templates unavailable for entries: {entries}")
