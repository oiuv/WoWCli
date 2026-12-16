"""Read a realm item record and compare it with observed character equipment."""

import struct

from wowcli.factions import FACTION_BY_RACE
from wowcli.gameplay import equipment, inventory, item_limits, item_sets, item_upgrades, location, professions, reforging, reputation
from wowcli.gameplay.inventory import SOULBOUND
from wowcli.session import emit_data


# InventoryType to ordinary comparison positions in build 18414.
SLOTS = {
    1: (0,), 2: (1,), 3: (2,), 4: (3,), 5: (4,), 6: (5,), 7: (6,), 8: (7,), 9: (8,),
    10: (9,), 11: (10, 11), 12: (12, 13), 13: (15,), 14: (16,), 15: (15,), 16: (14,),
    17: (15,), 18: (19, 20, 21, 22), 19: (18,), 20: (4,), 21: (15,), 22: (16,),
    23: (16,), 25: (15,), 26: (15,), 28: (15,),
}
BINDINGS = {0: "none", 1: "pickup", 2: "equip", 3: "use", 4: "quest"}
QUALITY = ("poor", "common", "uncommon", "rare", "epic", "legendary", "artifact", "heirloom")
STATS = {0: "mana", 1: "health", 3: "agility", 4: "strength", 5: "intellect", 7: "stamina",
         38: "attack_power", 45: "spell_power", **reforging.STAT_NAMES}

# Item::GetSkill in the 18414 realm. Zero means no proficiency check.
WEAPON_SKILLS = (44, 172, 45, 46, 54, 160, 229, 43, 55, 0, 136, 0, 0, 473, 0, 173, 176, 253, 226, 228, 356)
ARMOR_SKILLS = (0, 415, 414, 413, 293, 0, 433)


def proficiency_skill(base):
    skills = {2: WEAPON_SKILLS, 4: ARMOR_SKILLS}.get(base.item_class, ())
    return skills[base.subclass] if 0 <= base.subclass < len(skills) else 0


def base_stats(template):
    return [{"id": kind, "name": STATS.get(kind), "value": value} for kind, value in template.stats]


def item_level(world, template, obj):
    if obj is None:
        return template.item_level
    upgrade = obj.item_modifier(item_upgrades.UPGRADE_MODIFIER)
    if upgrade is None:
        return None
    if upgrade == 0:
        return template.item_level
    try:
        rule = world.client_catalog.item_upgrade_rules.get(upgrade)
    except (OSError, ValueError, struct.error):
        return None
    return template.item_level + rule.bonus if rule else None


def restrictions(world, template):
    """Compare Item::IsLimitedToAnotherMapOrZone with the observed location."""
    map_id = template.map_id or None
    zone_id = template.zone_id or None
    holiday = template.holiday_id or None
    catalog = world.client_catalog
    status = "unrestricted"
    if map_id or zone_id:
        try:
            here = location.current(world)
        except location.DATA_ERRORS:
            here = {}
        # Map 0 is a valid current map. A reported zone of zero means unknown.
        checks = [(map_id, here.get("map_id")), (zone_id, here.get("zone_id") or None)]
        if any(expected and actual is not None and expected != actual for expected, actual in checks):
            status = "mismatch"
        elif any(expected and actual is None for expected, actual in checks):
            status = "unknown"
        else:
            status = "match"
    return {"map_id": map_id, "map_name": location.entry_name(catalog, "map", map_id),
            "zone_id": zone_id, "zone_name": location.entry_name(catalog, "area", zone_id),
            "location_status": status, "holiday_id": holiday,
            "holiday_name": catalog.holiday_text(holiday)["name"] if holiday else None}


def requirements(world, template, skills_field):
    play = world.play
    level, cls, race = play.player_level(), play.char_class, world.char_race
    unmet = []
    if level is not None and level < template.required_level:
        unmet.append("level")
    if cls and not (template.class_mask & (1 << (cls - 1))):
        unmet.append("class")
    if race and not (template.race_mask & (1 << (race - 1))):
        unmet.append("race")
    team = FACTION_BY_RACE.get(race)
    if ((template.flags2 & 1 and team != "horde") or
            (template.flags2 & 2 and team != "alliance")):
        unmet.append("faction")
    rank = None
    if template.required_skill:
        rank = next((row["rank"] for row in professions.skill_ranks(play.me(), skills_field, effective=True)
                     if row["skill_id"] == template.required_skill), 0)
        if not rank or rank < template.required_skill_rank:
            unmet.append("skill")
    if template.required_spell and template.required_spell not in play.known_spells:
        unmet.append("spell")
    rep_rank = None
    if template.required_faction:
        standing = world.reputation.for_faction(world, template.required_faction)
        if standing and standing["rank"] is not None:
            rep_rank = reputation.RANK_NAMES.index(standing["rank"])
            if rep_rank < template.required_reputation:
                unmet.append("reputation")
    return {"level": template.required_level, "class_mask": template.class_mask, "race_mask": template.race_mask,
            "skill_id": template.required_skill or None, "skill_rank": template.required_skill_rank,
            "current_skill_rank": rank, "spell_id": template.required_spell or None,
            "reputation_faction": template.required_faction or None, "reputation_rank": template.required_reputation,
            "current_reputation_rank": rep_rank, "unmet": unmet}


def _resolve(play, field, args):
    if len(args) == 2:
        target = str(inventory.find_carried(play, args)[2])
    elif len(args) == 1:
        target = args[0]
        if target.isdecimal() and 0 < int(target) <= 0xFFFFFFFF:
            return int(target), None
    else:
        raise ValueError("usage: item-info ENTRY|ITEM_GUID|EQUIPMENT_SLOT or item-info BAG SLOT")
    item = equipment.owned_item(play, field, target)
    return item.obj.entry, item


def compare_equipment(world, writer, worn, slots, level, capacity):
    current = {}
    for slot in slots:
        if slot in worn:
            obj = world.play.objs.get(worn[slot])
            if obj is None or not obj.entry:
                raise ValueError("wait for equipped item details")
            current[slot] = obj
    if current:
        world.item_templates.fetch(world, writer, [(worn[i], obj.entry) for i, obj in current.items()])
    rows = []
    for slot in slots:
        row = {"slot": slot, "slot_name": inventory.SLOT_NAMES[slot], "equipped": None}
        if slot in current:
            obj = current[slot]
            prior = world.item_templates.records[obj.entry]
            old = item_level(world, prior, obj)
            row["equipped"] = {"guid": str(worn[slot]), "entry": obj.entry, "name": prior.name,
                               "item_level": old, "container_slots": prior.container_slots}
            if capacity:
                row["capacity_delta"] = capacity - prior.container_slots
            elif level is not None and old is not None:
                row["level_delta"] = level - old
        rows.append(row)
    return rows


def execute(world, writer, inventory_field, dynamic_flags, skills_field, args):
    play = world.play
    if play.me() is None:
        raise ValueError("wait for the character")
    entry, item = _resolve(play, inventory_field, args)
    world.item_templates.fetch(world, writer, [(item.guid if item else 0, entry)], appearance=True)
    template = world.item_templates.records[entry]
    base = world.item_templates.appearances[entry]
    level = item_level(world, template, item.obj if item else None)
    slots = SLOTS.get(template.inventory_type, ())
    worn = inventory.equipment_slots(play, inventory_field)
    comparison = compare_equipment(world, writer, worn, slots, level, template.container_slots)
    item_sets.compare_item(world, writer, inventory_field, skills_field, worn, comparison, entry,
                           item.guid if item else None)
    instance = None
    if item:
        flags = item.obj.u32(dynamic_flags)
        instance = {"guid": str(item.guid), "count": item.count, "bag": item.bag, "slot": item.slot,
                    "soulbound": bool(flags & SOULBOUND),
                    "temporarily_tradeable": bool(flags & inventory.BOP_TRADEABLE),
                    "refundable": bool(flags & inventory.REFUNDABLE),
                    "upgrade_id": item.obj.item_modifier(item_upgrades.UPGRADE_MODIFIER)}
    emit_data(world, "item_info", {
        "entry": entry, "name": template.name, "description": template.description,
        "realm_hotfixes": world.realm_hotfixes.for_item(entry),
        "item_set": item_sets.definition(world.client_catalog, template.item_set_id),
        "instance": instance, "class_id": base.item_class, "subclass_id": base.subclass,
        "quality": template.quality, "quality_name": QUALITY[template.quality] if template.quality < len(QUALITY) else None,
        "inventory_type": template.inventory_type, "base_item_level": template.item_level, "item_level": level,
        "requirements": requirements(world, template, skills_field),
        "restrictions": restrictions(world, template),
        "binding": BINDINGS.get(template.bonding), "stack_size": template.stack_size,
        "max_count": template.max_count, "container_slots": template.container_slots, "bag_family": template.bag_family,
        "unique_equipped": bool(template.flags & item_limits.UNIQUE_EQUIPPED),
        "limit_category": item_limits.definition(world.client_catalog, template.limit_category_id),
        "sell_price_copper": template.sell_price, "use_spell_ids": template.use_spells,
        "base_stats": base_stats(template),
        "first_page": template.first_page or None, "starts_quest": template.start_quest or None,
        "socket_colors": template.colors, "socket_bonus": template.bonus or None, "comparison": comparison,
    })
