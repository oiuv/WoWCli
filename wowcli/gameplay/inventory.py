"""Observe the character's current bags and equipment."""

import struct


BANK_SLOTS = range(39, 67)
BANK_BAG_SLOTS = range(67, 74)


def describe_item(world, guid, entry, count):
    try:
        record = world.client_catalog.lookup("item", entry)
    except (OSError, ValueError, struct.error):
        record = None
    return {"guid": str(guid), "entry": entry, "count": count, "name": record["name"] if record else None}


def snapshot(world, inventory_field):
    player = world.play
    me = player.me()
    if me is None:
        raise ValueError("player state has not arrived yet")

    bags = [dict(describe_item(world, guid, entry, count), bag=bag, slot=slot)
            for bag, slot, guid, entry, count in player.inventory()]
    equipped = []
    for slot in range(19):
        guid = me.u64(inventory_field + 2 * slot)
        if guid:
            obj = player.objs.get(guid)
            equipped.append(dict(describe_item(world, guid, obj.entry if obj else 0, 1), slot=slot))
    return {"bags": bags, "equipped": equipped}
