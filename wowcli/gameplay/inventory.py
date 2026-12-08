"""Observe the character's current bags and equipment."""

import struct


BACKPACK = 255
CARRIED_BAG_SLOTS = range(19, 23)
GEAR_NAMES = (
    "head", "neck", "shoulders", "shirt", "chest", "waist", "legs", "feet", "wrists",
    "hands", "finger1", "finger2", "trinket1", "trinket2", "back", "main-hand", "off-hand",
    "ranged", "tabard",
)
SLOT_NAMES = GEAR_NAMES + ("bag1", "bag2", "bag3", "bag4")
BANK_SLOTS = range(39, 67)
BANK_BAG_SLOTS = range(67, 74)


def describe_item(world, guid, entry, count):
    try:
        record = world.client_catalog.lookup("item", entry)
    except (OSError, ValueError, struct.error):
        record = None
    return {"guid": str(guid), "entry": entry, "count": count, "name": record["name"] if record else None}


def equipment_slots(player, inventory_field):
    slots = {}
    me = player.me()
    if me is not None:
        for slot in range(len(SLOT_NAMES)):
            guid = me.u64(inventory_field + 2 * slot)
            if guid:
                slots[slot] = guid
    return slots


def snapshot(world, inventory_field, durability_fields):
    player = world.play
    if player.me() is None:
        raise ValueError("player state has not arrived yet")

    bags = [dict(describe_item(world, guid, entry, count), bag=bag, slot=slot)
            for bag, slot, guid, entry, count in player.inventory()]
    equipped, equipped_bags = [], []
    durability_field, max_durability_field = durability_fields
    for slot, guid in equipment_slots(player, inventory_field).items():
        obj = player.objs.get(guid)
        item = dict(describe_item(world, guid, obj.entry if obj else 0, 1),
                    slot=slot, slot_name=SLOT_NAMES[slot])
        if slot in CARRIED_BAG_SLOTS:
            equipped_bags.append(item)
        else:
            maximum = obj.u32(max_durability_field) if obj is not None else 0
            item["durability"] = obj.u32(durability_field) if maximum else None
            item["max_durability"] = maximum or None
            equipped.append(item)
    return {"bags": bags, "equipped": equipped, "equipped_bags": equipped_bags}
