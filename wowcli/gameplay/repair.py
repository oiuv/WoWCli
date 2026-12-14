"""Repair equipped and carried items with the ordinary 18414 NPC request."""

import math

from wowcli.gameplay import equipment, inventory, npc_approach, repair_prices
from wowcli.session import emit_data


REPAIR_ITEM = 0x02C1
REPAIR_FLAG = 0x1000

# NPCHandler.cpp interleaves item (0) and NPC (1) GUID bytes.
MASK_ORDER = ((0, 2), (0, 5), (1, 3), None, (1, 7), (0, 4), (1, 2), (0, 0),
              (0, 3), (1, 6), (1, 1), (1, 4), (0, 6), (1, 5), (1, 0), (0, 7), (0, 1))
BYTE_ORDER = ((0, 2), (1, 1), (0, 1), (1, 4), (1, 7), (1, 3), (1, 2), (0, 7),
              (1, 5), (1, 0), (0, 5), (0, 3), (0, 4), (0, 6), (1, 6), (0, 0))


def request_packet(writer, vendor_guid, item_guid=0):
    parts = (item_guid.to_bytes(8, "little"), vendor_guid.to_bytes(8, "little"))
    bits = writer()
    for pair in MASK_ORDER:
        if pair is None:
            bits.bit(False)  # Pay from the character's wallet.
        else:
            part, index = pair
            bits.bit(parts[part][index] != 0)
    return bits.flush() + bytes(parts[part][index] ^ 1 for part, index in BYTE_ORDER if parts[part][index])


def read_items(world, inventory_field, durability_fields):
    player = world.play
    if player.me() is None:
        raise ValueError("player state has not arrived yet")
    slots = inventory.equipment_slots(player, inventory_field)
    items = [(inventory.BACKPACK, slot, guid) for slot, guid in slots.items()]
    items.extend((bag, slot, guid) for bag, slot, guid, _, _ in player.inventory())
    current_field, max_field = durability_fields
    rows = []
    for bag, slot, guid in items:
        obj = player.objs.get(guid)
        maximum = obj.u32(max_field) if obj is not None else 0
        if not maximum:
            continue
        equipped = bag == inventory.BACKPACK and slot < len(inventory.SLOT_NAMES)
        rows.append(dict(inventory.describe_item(world, guid, obj.entry, 1), bag=bag, slot=slot,
                         slot_name=inventory.SLOT_NAMES[slot] if equipped else None,
                         durability=obj.u32(current_field), max_durability=maximum))
    return rows


def _repairer(obj, npc_flags):
    return obj.alive() and bool(obj.u32(npc_flags) & REPAIR_FLAG)


def report_damage(world, args, npc_flags, faction_field, inventory_field, durability_fields, coinage_field):
    vendor = None
    if args:
        pos, guid = npc_approach.split_guid(args)
        if len(pos) != 1 or not 0 < int(pos[0]) < 1 << 32:
            raise ValueError("usage: repair-list [NPC_ENTRY [guid=GUID]]")
        vendor = world.play.nearest(int(pos[0]), ("unit",), lambda obj: (
            (guid is None or obj.guid == guid) and _repairer(obj, npc_flags)))
        if vendor is None:
            raise ValueError("repair merchant not visible. Check npc-services service=repair")
    items = read_items(world, inventory_field, durability_fields)
    damaged = [row for row in items if row["durability"] < row["max_durability"]]
    money = world.play.me().u64(coinage_field)
    emit_data(world, "repair_list", repair_prices.quote(world, damaged, money, vendor, faction_field))


def parse_order(verb, args, pos, options):
    allowed = {"guid", "wait", "range", "timeout", "stuck", "near", "within", "deaths",
               "quest", "onlyif", "careful", "crowd"}
    if len(args) != len(pos) + len(options) or options.keys() - allowed:
        raise ValueError("unknown or duplicate repair option. Use repair-list to preview costs")
    entry, target = parse_target(verb, pos)
    if not 0 < entry < 1 << 32:
        raise ValueError("repair NPC entry must be positive")
    guid = npc_approach.exact_guid(args, options)
    radius, wait = float(options.get("range", 3.5)), float(options.get("wait", 8))
    if not math.isfinite(radius) or radius <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("repair range must be positive and wait non-negative")
    return entry, target, guid, radius, wait


def approach(world, verb, args, order, npc_flags, timeout, stuck):
    entry, target, guid, radius, wait = order
    vendor = world.play.goto_object(verb, args, entry, ("unit",), radius, timeout, stuck,
                                    wait_s=wait, pred=lambda obj: _repairer(obj, npc_flags), target_guid=guid)
    if (vendor is None or world.play.objs.get(vendor.guid) is not vendor or vendor.entry != entry
            or (guid is not None and vendor.guid != guid) or not _repairer(vendor, npc_flags)):
        raise ValueError("selected repair merchant is no longer available")
    return vendor, target


def parse_target(command, args):
    if command == "repair-item":
        if len(args) == 2:
            return int(args[0]), (inventory.BACKPACK, equipment.slot_number(args[1]))
        if len(args) == 3:
            return int(args[0]), (int(args[1]), int(args[2]))
        raise ValueError("usage: repair-item NPC_ENTRY EQUIPMENT_SLOT or repair-item NPC_ENTRY BAG SLOT")
    if len(args) != 1:
        raise ValueError(f"usage: {command} NPC_ENTRY")
    return int(args[0]), None


def execute(world, writer, vendor, target, inventory_field, durability_fields, coinage_field):
    items = read_items(world, inventory_field, durability_fields)
    if target is not None:
        items = [row for row in items if (row["bag"], row["slot"]) == target]
        if not items:
            raise ValueError("no repairable item observed at that slot")
    candidates = [row for row in items if row["durability"] < row["max_durability"]]
    before = world.play.me().u64(coinage_field)
    current_field, _ = durability_fields
    tracked = {int(row["guid"]): row for row in candidates}

    def current(guid):
        obj = world.play.objs.get(guid)
        return obj.u32(current_field) if obj is not None else None

    if tracked:
        guid = next(iter(tracked)) if target is not None else 0
        world.send_packet(REPAIR_ITEM, request_packet(writer, vendor.guid, guid))
        world.play._wait(lambda: all(current(guid) == row["max_durability"] for guid, row in tracked.items()), 4.0)
        world.pump(0.25)

    changes = []
    remaining = []
    for guid, row in tracked.items():
        durability = current(guid)
        if durability is not None and durability > row["durability"]:
            changes.append(dict(row, durability_before=row["durability"], durability=durability))
        if durability != row["max_durability"]:
            remaining.append(dict(row, durability=durability))

    if not tracked:
        status = "already_full"
    elif not changes:
        status = "unconfirmed"
    else:
        status = "partially_repaired" if remaining else "repaired"
    after = world.play.me().u64(coinage_field)
    result = {"vendor": vendor.entry, "vendor_guid": str(vendor.guid),
              "status": status, "mode": "item" if target is not None else "all",
              "repaired": changes, "remaining": remaining, "money_before": before,
              "money_after": after, "spent_copper": before - after if after <= before else None}
    emit_data(world, "repair_result", result)
    return result
