"""Shared inventory observations and move requests for build 18414."""

import struct
from collections import Counter, defaultdict

from wowcli.packet import PacketGuid


BACKPACK = 255
SOULBOUND = 0x01
BOP_TRADEABLE = 0x0100
REFUNDABLE = 0x1000
WRAPPED = 0x08
PACK_SLOTS = range(23, 39)
SWAP_ITEM = 0x035D
ITEM_TIME_UPDATE = 0x18C1
CARRIED_BAG_SLOTS = range(19, 23)
GEAR_NAMES = (
    "head", "neck", "shoulders", "shirt", "chest", "waist", "legs", "feet", "wrists",
    "hands", "finger1", "finger2", "trinket1", "trinket2", "back", "main-hand", "off-hand",
    "ranged", "tabard",
)
SLOT_NAMES = GEAR_NAMES + ("bag1", "bag2", "bag3", "bag4")
BANK_SLOTS = range(39, 67)
BANK_BAG_SLOTS = range(67, 74)

# InventoryResult values from the 18414 server's Item.h.
REJECTION_REASONS = {
    1: "level_required",
    2: "skill_required",
    3: "wrong_slot",
    4: "bag_full",
    8: "proficiency_required",
    9: "no_equipment_slot",
    12: "no_equipment_slot",
    13: "two_handed_weapon_equipped",
    15: "wrong_bag_type",
    16: "wrong_bag_type",
    17: "item_limit",
    18: "no_equipment_slot",
    19: "cannot_stack",
    20: "not_equippable",
    21: "cannot_swap",
    22: "slot_empty",
    23: "item_not_found",
    25: "out_of_range",
    26: "invalid_split_count",
    29: "insufficient_money",
    30: "not_a_bag",
    32: "not_owner",
    36: "item_locked",
    38: "player_dead",
    39: "item_unavailable",
    43: "cannot_wrap_stackable",
    44: "cannot_wrap_equipped",
    45: "cannot_wrap_wrapped",
    46: "cannot_wrap_bound",
    47: "cannot_wrap_unique",
    48: "cannot_wrap_bag",
    49: "loot_gone",
    50: "inventory_full",
    51: "bank_full",
    52: "vendor_sold_out",
    53: "bag_full",
    54: "item_not_found",
    55: "cannot_stack",
    56: "bag_full",
    57: "vendor_sold_out",
    60: "in_combat",
    62: "bag_full",
    66: "loot_unavailable",
    67: "unique_equipped",
    68: "missing_vendor_requirements",
    74: "bag_full",
    75: "equipped_category_limit",
    76: "unique_socketed_gem",
    84: "carried_category_limit",
    85: "socketed_category_limit",
    89: "equipped_category_limit",
    91: "inventory_full_mailed",
    93: "invalid_purchase_quantity",
}


def failure_details(code, *, code_field="inventory_error"):
    return {code_field: code, "inventory_reason": REJECTION_REASONS.get(code, "unknown")}


# Player::SendEquipError interleaves the two item GUIDs.
_ERROR_MASKS = (
    (1, 4), (0, 3), (1, 6), (1, 2), (0, 4), (1, 5), (0, 1), (0, 6),
    (1, 0), (1, 3), (1, 1), (0, 2), (0, 0), (0, 5), (0, 7), (1, 7),
)
_ERROR_SEQS_AFTER_BAG_TYPE = (
    (1, 6), (0, 4), (0, 0), (0, 7), (0, 3), (1, 1), (1, 5), (0, 5),
    (1, 7), (1, 2), (0, 1), (0, 6), (0, 2), (1, 3), (1, 4),
)


def item_charges(item, field):
    values = (item.u32(field + index) for index in range(5))
    return tuple(abs(value - 0x100000000 if value & 0x80000000 else value) for value in values)


def decode_failure(reader):
    if not reader.remaining():
        return None
    items = PacketGuid(), PacketGuid()
    for item, index in _ERROR_MASKS:
        items[item].masks(reader, (index,))
    items[1].seqs(reader, (0,))
    reader.read_u8()  # bag type
    for item, index in _ERROR_SEQS_AFTER_BAG_TYPE:
        items[item].seqs(reader, (index,))
    return reader.read_u8(), tuple(item.value() for item in items)


def send_move(world, opcode, body, guid, observed, timeout, completed_status, *, related_guids=()):
    targets = {guid, *related_guids}
    world.inventory_failure = None
    world.send_packet(opcode, body)

    def rejected():
        result = world.inventory_failure
        return result if result and result[0] and targets.intersection(result[1]) else None

    world.play._wait(lambda: observed() or rejected() is not None, timeout)
    if observed():
        return {"status": completed_status}
    error = rejected()
    if error:
        return {"status": "rejected", **failure_details(error[0], code_field="reason_code")}
    return {"status": "unconfirmed"}


def swap_packet(source, destination):
    source_bag, source_slot = source
    destination_bag, destination_slot = destination
    # Use both positional pairs without optional overrides.
    return bytes((source_slot, source_bag, destination_bag, destination_slot, 0b10111100))


def decode_item_time(reader):
    item = PacketGuid()
    item.masks(reader, (5, 3, 4, 1, 2, 6, 0, 7))
    item.seqs(reader, (2, 6, 7, 4, 0, 3, 5, 1))
    seconds = reader.read_u32()
    if reader.remaining() or not item.value():
        raise ValueError("invalid item time update")
    return {"item_guid": str(item.value()), "expiration_seconds": seconds}


def describe_item(world, guid, entry, count, expiration_field=None):
    try:
        record = world.client_catalog.lookup("item", entry)
    except (OSError, ValueError, struct.error):
        record = None
    row = {"guid": str(guid), "entry": entry, "count": count, "name": record["name"] if record else None}
    if expiration_field is not None:
        obj = world.play.objs.get(guid)
        seconds = obj.u32(expiration_field) if obj is not None else None
        if seconds:
            row["expiration_seconds"] = seconds
    return row


def find_carried(player, args, *, allow_entry=False):
    """Resolve one carried item without selecting between duplicate copies."""
    if len(args) == 2 and all(arg.isdecimal() for arg in args):
        position = tuple(map(int, args))
        matches = [row for row in player.inventory() if row[:2] == position]
    elif len(args) == 1:
        try:
            value = int(args[0], 16 if args[0].lower().startswith("0x") else 10)
        except ValueError:
            raise ValueError("expected an item GUID or bag and slot") from None
        index = 3 if allow_entry and 0 < value <= 0xFFFFFFFF else 2
        matches = [row for row in player.inventory() if row[index] == value]
    else:
        raise ValueError("specify one item or BAG SLOT from inventory-state")
    if len(matches) > 1:
        raise ValueError("multiple copies found, use an item GUID or BAG SLOT from inventory-state")
    if not matches or not matches[0][3]:
        raise ValueError("no matching carried item, use inventory-state to list bag positions")
    return matches[0]


def equipment_slots(player, inventory_field):
    slots = {}
    me = player.me()
    if me is not None:
        for slot in range(len(SLOT_NAMES)):
            guid = me.u64(inventory_field + 2 * slot)
            if guid:
                slots[slot] = guid
    return slots


def stack_limit(stack_size):
    # ItemTemplate::GetMaxStackSize uses the sentinel for nonpositive and INT_MAX stacks.
    return stack_size if 0 < stack_size < 0x7FFFFFFF else 0x7FFFFFFE


def carried_counts(player):
    counts = Counter()
    for _, _, _, entry, count in player.inventory():
        counts[entry] += count
    return counts


def carried_space(player, carried, equipped):
    occupied = defaultdict(set)
    for bag, slot, *_ in carried:
        occupied[bag].add(slot)

    containers = []
    for bag in (BACKPACK, *(slot for slot in CARRIED_BAG_SLOTS if slot in equipped)):
        slots = player.carried_slot_range(bag)
        name = "backpack" if bag == BACKPACK else SLOT_NAMES[bag]
        empty = [slot for slot in slots if slot not in occupied[bag]] if slots else None
        containers.append({"bag": bag, "name": name, "capacity": len(slots) or None,
                           "used": len(slots) - len(empty) if empty is not None else None,
                           "free": len(empty) if empty is not None else None, "empty_slots": empty})

    known = all(row["capacity"] is not None for row in containers)
    totals = {key: sum(row[key] for row in containers) if known else None
              for key in ("capacity", "used", "free")}
    return dict(totals, containers=containers)


def snapshot(world, inventory_field, durability_fields, expiration_field=None, *, expiring=False):
    player = world.play
    if player.me() is None:
        raise ValueError("player state has not arrived yet")

    carried = player.inventory()
    slots = equipment_slots(player, inventory_field)
    space = carried_space(player, carried, slots)
    capacities = {row["bag"]: row["capacity"] for row in space["containers"]}
    bags = [dict(describe_item(world, guid, entry, count, expiration_field), bag=bag, slot=slot)
            for bag, slot, guid, entry, count in carried]
    equipped, equipped_bags = [], []
    durability_field, max_durability_field = durability_fields
    for slot, guid in slots.items():
        obj = player.objs.get(guid)
        item = dict(describe_item(world, guid, obj.entry if obj else 0, 1, expiration_field),
                    slot=slot, slot_name=SLOT_NAMES[slot])
        if slot in CARRIED_BAG_SLOTS:
            equipped_bags.append(dict(item, capacity=capacities[slot] or 0))
        else:
            maximum = obj.u32(max_durability_field) if obj is not None else 0
            item["durability"] = obj.u32(durability_field) if maximum else None
            item["max_durability"] = maximum or None
            equipped.append(item)
    groups = {"bags": bags, "equipped": equipped, "equipped_bags": equipped_bags}
    if expiring:
        for key, items in groups.items():
            timed = (row for row in items if "expiration_seconds" in row)
            groups[key] = sorted(timed, key=lambda row: row["expiration_seconds"])
    return {**groups, "bag_space": space}
