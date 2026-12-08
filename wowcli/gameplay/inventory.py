"""Shared inventory observations and move requests for build 18414."""

import struct

from wowcli.packet import PacketGuid


BACKPACK = 255
PACK_SLOTS = range(23, 39)
SWAP_ITEM = 0x035D
CARRIED_BAG_SLOTS = range(19, 23)
GEAR_NAMES = (
    "head", "neck", "shoulders", "shirt", "chest", "waist", "legs", "feet", "wrists",
    "hands", "finger1", "finger2", "trinket1", "trinket2", "back", "main-hand", "off-hand",
    "ranged", "tabard",
)
SLOT_NAMES = GEAR_NAMES + ("bag1", "bag2", "bag3", "bag4")
BANK_SLOTS = range(39, 67)
BANK_BAG_SLOTS = range(67, 74)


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


def send_move(world, opcode, body, guid, observed, timeout, completed_status):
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


def swap_packet(source, destination):
    source_bag, source_slot = source
    destination_bag, destination_slot = destination
    # Use both positional pairs without optional overrides.
    return bytes((source_slot, source_bag, destination_bag, destination_slot, 0b10111100))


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
            equipped_bags.append(dict(item, capacity=len(player.carried_slot_range(slot))))
        else:
            maximum = obj.u32(max_durability_field) if obj is not None else 0
            item["durability"] = obj.u32(durability_field) if maximum else None
            item["max_durability"] = maximum or None
            equipped.append(item)
    return {"bags": bags, "equipped": equipped, "equipped_bags": equipped_bags}
