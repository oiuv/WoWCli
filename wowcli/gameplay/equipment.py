"""Equip and remove specific items using the 18414 inventory protocol."""

from wowcli.gameplay import inventory
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


AUTO_EQUIP_ITEM = 0x025F
AUTO_STORE_BAG_ITEM = 0x067C
SWAP_ITEM = 0x035D
COMMANDS = {"equip-from", "unequip"}

# Player::SendEquipError interleaves the two item GUIDs.
_ERROR_MASKS = (
    (1, 4), (0, 3), (1, 6), (1, 2), (0, 4), (1, 5), (0, 1), (0, 6),
    (1, 0), (1, 3), (1, 1), (0, 2), (0, 0), (0, 5), (0, 7), (1, 7),
)
_ERROR_SEQS_AFTER_BAG_TYPE = (
    (1, 6), (0, 4), (0, 0), (0, 7), (0, 3), (1, 1), (1, 5), (0, 5),
    (1, 7), (1, 2), (0, 1), (0, 6), (0, 2), (1, 3), (1, 4),
)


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


def _move(world, opcode, body, guid, observed, timeout, completed_status):
    world.inventory_failure = None
    world.send_packet(opcode, body)

    def rejected():
        result = world.inventory_failure
        return result if result and result[0] and guid in result[1] else None

    world.play._wait(lambda: observed() or rejected() is not None, timeout)
    if observed():
        return {"status": completed_status}
    error = rejected()
    if error:
        return {"status": "rejected", "reason_code": error[0]}
    return {"status": "unconfirmed"}


def slot_number(value):
    name = value.lower()
    if name in inventory.SLOT_NAMES:
        return inventory.SLOT_NAMES.index(name)
    if name.isdecimal() and int(name) < len(inventory.SLOT_NAMES):
        return int(name)
    raise ValueError(f"unknown equipment slot: {value}")


def report(world, slot, guid, entry, count=1):
    return {
        "slot": slot,
        "slot_name": inventory.SLOT_NAMES[slot] if slot is not None else None,
        "item": inventory.describe_item(world, guid, entry, count) if guid else None,
    }


def equip_carried(world, inventory_field, item, target=None, timeout=5.0):
    bag, slot, guid, entry, count = item
    if target is None:
        opcode, body = AUTO_EQUIP_ITEM, bytes((slot, bag))
    else:
        # ItemHandler::HandleSwapItem uses the four positional bytes. The final
        # six bits carry the count (2) and four flags to use those positions.
        opcode, body = SWAP_ITEM, bytes((slot, bag, inventory.BACKPACK, target, 0b10111100))

    actual = None

    def confirmed():
        nonlocal actual
        slots = inventory.equipment_slots(world.play, inventory_field)
        actual = next((key for key, worn_guid in slots.items() if worn_guid == guid), None)
        return actual is not None and (target is None or target == actual)

    outcome = _move(world, opcode, body, guid, confirmed, timeout, "equipped")
    return dict(report(world, actual, guid, entry, count), direction="equip", source_bag=bag,
                source_slot=slot, requested_slot=target, **outcome)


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
    outcome = _move(world, AUTO_STORE_BAG_ITEM, body, guid, confirmed, 5.0, "unequipped")
    return dict(result, direction="unequip", requested_bag=bag or None,
                destination_bag=destination[0] if destination else None,
                destination_slot=destination[1] if destination else None, **outcome)


def execute(world, inventory_field, command, pos, options):
    if world.play.me() is None or world.play.is_dead():
        raise ValueError("the player must be alive and in the world")
    if command == "equip-from":
        if len(pos) != 2 or set(options) - {"to"}:
            raise ValueError("usage: equip-from BAG SLOT [to=EQUIPMENT_SLOT]")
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
