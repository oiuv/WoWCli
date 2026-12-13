"""Equip and remove specific items using the 18414 inventory protocol."""

from dataclasses import dataclass

from wowcli.gameplay import inventory
from wowcli.session import emit_data


AUTO_EQUIP_ITEM = 0x025F
AUTO_EQUIP_ITEM_SLOT = 0x036F
AUTO_STORE_BAG_ITEM = 0x067C
TYPEID_CONTAINER = 2
COMMANDS = {"equip-from", "unequip"}

def slot_name(value):
    name = value.casefold()
    return {"mainhand": "main-hand", "offhand": "off-hand"}.get(name, name)


def slot_number(value):
    name = slot_name(value)
    if name in inventory.SLOT_NAMES:
        return inventory.SLOT_NAMES.index(name)
    if name.isdecimal() and int(name) < len(inventory.SLOT_NAMES):
        return int(name)
    raise ValueError(f"unknown equipment slot: {value}")


@dataclass(frozen=True)
class OwnedItem:
    guid: int
    obj: object
    bag: int
    slot: int
    count: int


def owned_item(player, inventory_field, target):
    worn = inventory.equipment_slots(player, inventory_field)
    if slot_name(target) in inventory.SLOT_NAMES:
        guid = worn.get(slot_number(target))
    else:
        try:
            guid = int(target, 16 if target.lower().startswith("0x") else 10)
        except ValueError:
            raise ValueError(f"expected an item GUID or equipment slot: {target}") from None

    for slot, worn_guid in worn.items():
        if worn_guid == guid:
            location = inventory.BACKPACK, slot, 1
            break
    else:
        location = next(((bag, slot, count) for bag, slot, entry_guid, _, count in player.inventory()
                         if entry_guid == guid), None)

    if location is None:
        raise ValueError(f"no owned item for {target}; use inventory-state to list item GUIDs")
    item = player.objs.get(guid)
    if item is None or not item.entry:
        raise ValueError(f"item data for {target} is unavailable")
    return OwnedItem(guid, item, *location)


def report(world, slot, guid, entry, count=1):
    return {
        "slot": slot,
        "slot_name": inventory.SLOT_NAMES[slot] if slot is not None else None,
        "item": inventory.describe_item(world, guid, entry, count) if guid else None,
    }


def equip_carried(world, inventory_field, item, target=None, timeout=5.0):
    bag, slot = item[:2]
    if target is None:
        opcode, body = AUTO_EQUIP_ITEM, bytes((slot, bag))
    else:
        opcode = inventory.SWAP_ITEM
        body = inventory.swap_packet((bag, slot), (inventory.BACKPACK, target))

    return _equip(world, inventory_field, item, target, opcode, body, timeout)


def _equip(world, inventory_field, item, target, opcode, body, timeout):
    bag, slot, guid, entry, count = item
    actual = None

    def confirmed():
        nonlocal actual
        slots = inventory.equipment_slots(world.play, inventory_field)
        actual = next((key for key, worn_guid in slots.items() if worn_guid == guid), None)
        return actual is not None and (target is None or target == actual)

    outcome = inventory.send_move(world, opcode, body, guid, confirmed, timeout, "equipped")
    return dict(report(world, actual, guid, entry, count), direction="equip", source_bag=bag,
                source_slot=slot, requested_slot=target, **outcome)


def equip_instance(world, writer, inventory_field, source, target):
    item = owned_item(world.play, inventory_field, source)
    if item.bag == inventory.BACKPACK and item.slot == target:
        return dict(report(world, target, item.guid, item.obj.entry), direction="equip", status="already_equipped",
                    source_bag=item.bag, source_slot=item.slot, requested_slot=target, request_sent=False)

    row = (item.bag, item.slot, item.guid, item.obj.entry, item.count)
    if target in inventory.CARRIED_BAG_SLOTS:
        if item.obj.typeid != TYPEID_CONTAINER:
            raise ValueError("choose a bag for a bag slot")
        if item.bag == target:
            raise ValueError("move the replacement bag out of its destination bag first")
        # HandleAutoEquipItemSlotOpcode stops at slot 18. Resolve the bag's current
        # coordinates immediately before the swap and still confirm the exact GUID.
        return dict(equip_carried(world, inventory_field, row, target), request_sent=True)
    if item.bag == inventory.BACKPACK and item.slot in inventory.CARRIED_BAG_SLOTS:
        raise ValueError("choose a bag slot for an equipped bag")

    # CMSG_AUTOEQUIP_ITEM_SLOT addresses the exact copy even if its bag position changes.
    raw = item.guid.to_bytes(8, "little")
    bits = writer()
    for index in (6, 3, 0):
        bits.bit(bool(raw[index]))
    bits.bits(0, 2)  # no optional inventory positions
    for index in (7, 5, 2, 1, 4):
        bits.bit(bool(raw[index]))
    body = bytes([target]) + bits.flush()
    body += bytes(raw[i] ^ 1 for i in (6, 3, 1, 7, 2, 0, 4, 5) if raw[i])
    result = _equip(world, inventory_field, row, target, AUTO_EQUIP_ITEM_SLOT, body, 5.0)
    return dict(result, request_sent=True)


def unequip(world, inventory_field, slot, bag):
    player = world.play
    guid = inventory.equipment_slots(player, inventory_field).get(slot)
    if guid is None:
        return dict(report(world, slot, None, 0), direction="unequip", status="already_empty")

    item = player.objs.get(guid)
    result = report(world, slot, guid, item.entry if item else 0)
    destination = None

    def confirmed():
        nonlocal destination
        destination = next((row[:2] for row in player.inventory() if row[2] == guid), None)
        still_equipped = inventory.equipment_slots(player, inventory_field).get(slot) == guid
        return destination is not None and not still_equipped and (bag == 0 or destination[0] == bag)

    body = bytes((slot, inventory.BACKPACK, bag))
    outcome = inventory.send_move(world, AUTO_STORE_BAG_ITEM, body, guid, confirmed, 5.0, "unequipped")
    return dict(result, direction="unequip", requested_bag=bag or None,
                destination_bag=destination[0] if destination else None,
                destination_slot=destination[1] if destination else None, **outcome)


def execute(world, writer, inventory_field, command, pos, options):
    if world.play.me() is None or world.play.is_dead():
        raise ValueError("the player must be alive and in the world")
    if command == "equip-from" and len(pos) == 1 and set(options) == {"to"}:
        result = equip_instance(world, writer, inventory_field, pos[0], slot_number(options["to"]))
    elif command == "equip-from":
        if len(pos) != 2 or set(options) - {"to"}:
            raise ValueError("usage: equip-from BAG SLOT [to=SLOT] | equip-from ITEM_GUID_OR_SLOT_NAME to=SLOT")
        coordinates = tuple(int(value) for value in pos)
        item = next((row for row in world.play.inventory() if row[:2] == coordinates), None)
        if item is None:
            raise ValueError(f"no carried item at bag {coordinates[0]}, slot {coordinates[1]}")
        target = slot_number(options["to"]) if "to" in options else None
        result = equip_carried(world, inventory_field, item, target)
    else:
        if len(pos) != 1 or set(options) - {"bag"}:
            raise ValueError("usage: unequip EQUIPMENT_SLOT [bag=BAG]")
        bag = int(options.get("bag", "0"))
        if bag not in (0, inventory.BACKPACK) and bag not in inventory.CARRIED_BAG_SLOTS:
            raise ValueError("destination bag must be 255 (backpack) or an equipped bag slot from 19 to 22")
        result = unequip(world, inventory_field, slot_number(pos[0]), bag)

    emit_data(world, "equipment_move", result)
