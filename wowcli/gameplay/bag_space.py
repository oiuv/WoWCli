"""Estimate how many more copies of a particular item fit in carried inventory."""

from wowcli.gameplay import inventory, item_limits
from wowcli.session import emit_data


# ItemCanGoIntoBag uses the container subclass, not the bag's own BagFamily.
CONTAINERS = {
    0: ("general", 0), 1: ("soul_shards", 0x04), 2: ("herbs", 0x20),
    3: ("enchanting", 0x40), 4: ("engineering", 0x80), 5: ("gems", 0x200),
    6: ("mining", 0x400), 7: ("leatherworking", 0x08), 8: ("inscription", 0x10),
    9: ("fishing", 0x8000), 10: ("cooking", 0x10000),
}
QUIVERS = {2: ("arrows", 1), 3: ("bullets", 2)}
MAX_INT = 0x7FFFFFFF


def _family(base):
    if base.item_class == 1:
        return CONTAINERS.get(base.subclass)
    if base.item_class == 11:
        return QUIVERS.get(base.subclass)
    return None


def _physical(world, template, entry, carried, bags):
    # ItemTemplate::GetMaxStackSize uses the same sentinel for nonpositive and INT_MAX stacks.
    stack = template.stack_size if 0 < template.stack_size < MAX_INT else MAX_INT - 1
    partial = [{"bag": bag, "slot": slot, "count": count, "room": stack - count}
               for bag, slot, _, item, count in carried if item == entry and count < stack]
    space = inventory.carried_space(world.play, carried, bags)
    free, unknown = 0, any(not item for _, _, _, item, _ in carried)
    for row in space["containers"]:
        bag = row["bag"]
        bag_entry = bags[bag][1] if bag != inventory.BACKPACK else None
        if bag == inventory.BACKPACK:
            family = ("backpack", 0)
        elif bag_entry:
            family = _family(world.item_templates.appearances[bag_entry])
        else:
            family = None
        kind, mask = family or ("unknown", None)
        accepts = None if mask is None else not mask or bool(template.bag_family & mask)
        row.update(entry=bag_entry, kind=kind, accepts=accepts)
        if accepts is None or (accepts and row["free"] is None):
            unknown = True
        elif accepts:
            free += row["free"]
    room = free * stack + sum(part["room"] for part in partial)
    return {"stack_size": stack, "partial_stacks": partial, "containers": space["containers"],
            "compatible_free_slots": None if unknown else free, "slot_capacity": None if unknown else room}


def _ownership(world, first_slot, carried, equipped):
    """Include bank contents and the bank bags themselves in possession checks."""
    player = world.play
    owned = [(guid, item, count) for _, _, guid, item, count in carried + equipped + player.bank_inventory()]
    for slot in inventory.BANK_BAG_SLOTS:
        guid = player.me().u64(first_slot + 2 * slot)
        if guid:
            bag = player.objs.get(guid)
            owned.append((guid, bag.entry if bag else 0, 1))
    return owned


def _limits(world, writer, first_slot, template, entry, carried, equipped):
    if template.max_count == MAX_INT:
        return [], False
    category = item_limits.definition(world.client_catalog, template.limit_category_id)
    unavailable = bool(category and category["status"] != "known")
    shared = category and category.get("mode") == "have"
    if template.max_count <= 0 and not shared:
        return [], unavailable

    owned = _ownership(world, first_slot, carried, equipped)
    limits = []
    if template.max_count > 0:
        count = sum(n for _, item, n in owned if item == entry)
        limits.append({"reason": "item_limit", "maximum": template.max_count, "owned": count})
    if shared:
        templates = world.item_templates
        templates.fetch(world, writer, [(guid, item) for guid, item, _ in owned if item])
        count = sum(n for _, item, n in owned if item and templates.records[item].limit_category_id == category["id"])
        limits.append({"reason": "carried_category_limit", "category": category,
                       "maximum": category["maximum"], "owned": count})
    return limits, unavailable or any(not item for _, item, _ in owned)


def execute(world, writer, first_slot, args):
    if (len(args) not in (1, 2) or not args[0].isdecimal()
            or len(args) == 2 and (not args[1].startswith("count=") or not args[1][6:].isdecimal())):
        raise ValueError("usage: bag-space ITEM_ENTRY [count=N]")
    entry = int(args[0])
    count = int(args[1][6:]) if len(args) == 2 else 1
    if not 0 < entry <= 0xFFFFFFFF or not 0 < count <= 0xFFFFFFFF:
        raise ValueError("bag-space requires a positive item ID and count")
    emit_data(world, "bag_space", estimate(world, writer, first_slot, entry, count))


def estimate(world, writer, first_slot, entry, count):
    player = world.play
    if player.me() is None:
        raise ValueError("wait for the character")
    equipped = player.equipped_inventory()
    bags = {slot: (guid, item) for _, slot, guid, item, _ in equipped if slot in inventory.CARRIED_BAG_SLOTS}
    templates = world.item_templates
    templates.fetch(world, writer, [(0, entry)] + [row for row in bags.values() if row[1]], appearance=True)
    template = templates.records[entry]
    carried = player.inventory()
    space = _physical(world, template, entry, carried, bags)
    limits, unknown = _limits(world, writer, first_slot, template, entry, carried, equipped)
    room = space["slot_capacity"]
    reason = None
    if room is not None and not unknown:
        for limit in limits:
            remaining = max(0, limit["maximum"] - limit["owned"])
            if remaining < room:
                room, reason = remaining, limit["reason"]
        fits = room >= count
        reason = None if fits else reason or "inventory_full"
    else:
        room, fits, reason = None, None, "limit_unknown" if unknown else "space_unknown"
    return {
        "entry": entry, "name": template.name, "requested_count": count, "bag_family": template.bag_family,
        "carried_count": sum(n for _, _, _, item, n in carried if item == entry),
        "additional_capacity": room, "fits": fits, "reason": reason, "limits": limits, **space,
    }
