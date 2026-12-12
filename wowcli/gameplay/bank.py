"""Personal bank interactions for the 18414 client."""

import struct

from wowcli.gameplay import inventory, merchant
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


BANKER_FLAG = 0x20000
BANKER_ACTIVATE = 0x02E9
BUY_BANK_SLOT = 0x12F2
SHOW_BANK = 0x0007
AUTOBANK_ITEM = 0x066D
AUTOSTORE_BANK_ITEM = 0x02CF
COMMANDS = {"bank-list", "bank-buy-slot", "bank-deposit", "bank-withdraw"}


def decode_open(reader):
    guid = PacketGuid()
    guid.masks(reader, (2, 4, 3, 6, 5, 1, 7, 0))
    guid.seqs(reader, (7, 0, 5, 3, 6, 1, 4, 2))
    if reader.remaining():
        raise ValueError("invalid bank reply trailer")
    return guid.value()


def _open(world, encode, npc):
    replies = world.npc_services.replies
    replies.pop(SHOW_BANK, None)
    body = encode(npc.guid, (4, 5, 0, 6, 1, 2, 7, 3), (1, 7, 2, 5, 6, 3, 0, 4))
    world.send_packet(BANKER_ACTIVATE, body)
    if not world.play._wait(lambda: replies.get(SHOW_BANK) == npc.guid, 5.0):
        raise ValueError("bank did not open")


def _move(world, command, bag, slot):
    depositing = command == "bank-deposit"
    player = world.play
    source, destination = player.inventory, player.bank_inventory
    if not depositing:
        source, destination = destination, source

    before = source()
    item = next((item for item in before if item[:2] == (bag, slot)), None)
    if item is None:
        raise ValueError(f"no item at bag {bag}, slot {slot}")
    _, _, guid, entry, count = item
    if not entry:
        raise ValueError("item details have not arrived from the realm")

    def total(items):
        return sum(row[4] for row in items if row[3] == entry)

    source_before, destination_before = total(before), total(destination())
    opcode = AUTOBANK_ITEM if depositing else AUTOSTORE_BANK_ITEM
    world.send_packet(opcode, struct.pack("<BB", slot, bag))
    removed, added = 0, 0

    def confirmed():
        nonlocal removed, added
        removed = source_before - total(source())
        added = total(destination()) - destination_before
        return removed == added == count

    moved = player._wait(confirmed, 5.0)
    return {
        "direction": "deposit" if depositing else "withdraw",
        "source_bag": bag,
        "source_slot": slot,
        "item": inventory.describe_item(world, guid, entry, count),
        "source_decrease": removed,
        "destination_increase": added,
        "status": "moved" if moved else "unconfirmed",
    }


def unlocked_slots(player, bytes_field):
    me = player.me()
    if me is None:
        raise ValueError("wait for the character")
    count = (me.u32(bytes_field) >> 16) & 0xFF
    if count > len(inventory.BANK_BAG_SLOTS):
        raise ValueError("invalid bank bag count from realm")
    return count


def quote(world, bytes_field):
    count = unlocked_slots(world.play, bytes_field)
    maximum = len(inventory.BANK_BAG_SLOTS)
    slot = price = None
    if count < maximum:
        slot = inventory.BANK_BAG_SLOTS[count]
        try:
            price = world.client_catalog.bank_slot_price(count + 1)
        except (OSError, ValueError, struct.error):
            pass
    return {"unlocked": count, "maximum": maximum, "next_slot": slot, "price_copper": price}


def bag_slots(world, fields, items):
    bytes_field, inventory_field, size_field = fields
    result = quote(world, bytes_field)
    slots = []
    for slot in inventory.BANK_BAG_SLOTS[:result["unlocked"]]:
        guid = world.play.me().u64(inventory_field + 2 * slot)
        obj = world.play.objs.get(guid)
        capacity = obj.u32(size_field) if obj else None
        used = sum(row["bag"] == slot for row in items)
        slots.append({"slot": slot, "guid": str(guid) if guid else None, "entry": obj.entry if obj else None,
                      "capacity": capacity, "used": used})
    return dict(result, slots=slots)


def buy_slot(world, encode, npc, bytes_field, confirmation):
    before = quote(world, bytes_field)
    slot, price = before["next_slot"], before["price_copper"]
    if slot is None:
        return dict(before, status="at_limit")
    if price is None:
        return dict(before, status="price_unavailable")
    if confirmation is None:
        return dict(before, status="preview")
    if confirmation != (slot, price):
        return dict(before, status="quote_changed")
    player = world.play
    money = player.money_copper()
    if price > money:
        return dict(before, status="insufficient_funds")
    replies = world.npc_services.replies
    replies.pop(merchant.BUY_FAILED, None)
    body = encode(npc.guid, (7, 6, 1, 3, 2, 0, 4, 5), (3, 5, 1, 6, 7, 2, 0, 4))
    world.send_packet(BUY_BANK_SLOT, body)

    def failure():
        reply = replies.get(merchant.BUY_FAILED)
        if reply and reply[1] in (0, npc.guid) and reply[2] == 0:
            return reply[0]

    def bought():
        return (unlocked_slots(player, bytes_field) == before["unlocked"] + 1
                and money - player.money_copper() == price)

    player._wait(lambda: bought() or failure() is not None, 5.0)
    result = dict(before, spent_copper=money - player.money_copper(), unlocked_after=unlocked_slots(player, bytes_field))
    if bought():
        return dict(result, status="bought")
    if failure() is not None:
        return dict(result, status="rejected", reason_code=failure())
    return dict(result, status="unconfirmed")


def open_at(world, encode, npc_flags, command, args, entry):
    if world.play.is_dead():
        raise ValueError("the player must be alive")

    npc = world.play.goto_object(command, args, entry, ("unit",), 3.5, 90.0, 15.0,
                                 pred=lambda obj: obj.alive() and bool(obj.u32(npc_flags) & BANKER_FLAG))
    if npc is None:
        raise ValueError("banker is no longer visible")
    _open(world, encode, npc)
    return npc


def execute(world, encode, npc_flags, command, args, fields):
    listing = command == "bank-list"
    buying = command == "bank-buy-slot"
    if buying:
        if len(args) not in (1, 3) or not all(arg.isdecimal() for arg in args):
            raise ValueError("usage: bank-buy-slot BANKER_ENTRY [SLOT PRICE_COPPER]")
        confirmation = tuple(map(int, args[1:])) if len(args) == 3 else None
    elif len(args) != (1 if listing else 3):
        raise ValueError(f"usage: {command} BANKER_ENTRY" + ("" if listing else " BAG SLOT"))
    entry = int(args[0])
    if not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("banker entry must be a positive template ID")
    if not listing and not buying:
        bag, slot = (int(value) for value in args[1:])
        if not (0 <= bag <= 255 and 0 <= slot <= 255):
            raise ValueError("bag and slot must be between 0 and 255")
    npc = open_at(world, encode, npc_flags, command, args, entry)
    if listing:
        items = [dict(inventory.describe_item(world, guid, item_entry, count), bag=b, slot=s)
                 for b, s, guid, item_entry, count in world.play.bank_inventory()]
        emit_data(world, "bank_list", {"banker_entry": entry, "banker_guid": str(npc.guid),
                                      "main_slots": len(inventory.BANK_SLOTS), "items": items,
                                      "bag_slots": bag_slots(world, fields, items)})
    elif buying:
        result = buy_slot(world, encode, npc, fields[0], confirmation)
        emit_data(world, "bank_slot_purchase", dict(result, banker_entry=entry, banker_guid=str(npc.guid)))
    else:
        emit_data(world, "bank_move", dict(_move(world, command, bag, slot), banker_entry=entry))
