"""Personal bank interactions for the 18414 client."""

import struct

from wowcli.gameplay import inventory
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


BANKER_FLAG = 0x20000
BANKER_ACTIVATE = 0x02E9
SHOW_BANK = 0x0007
AUTOBANK_ITEM = 0x066D
AUTOSTORE_BANK_ITEM = 0x02CF
COMMANDS = {"bank-list", "bank-deposit", "bank-withdraw"}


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


def execute(world, encode, npc_flags, command, args):
    listing = command == "bank-list"
    if len(args) != (1 if listing else 3):
        raise ValueError(f"usage: {command} BANKER_ENTRY" + ("" if listing else " BAG SLOT"))
    entry = int(args[0])
    if not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("banker entry must be a positive template ID")
    if not listing:
        bag, slot = (int(value) for value in args[1:])
        if not (0 <= bag <= 255 and 0 <= slot <= 255):
            raise ValueError("bag and slot must be between 0 and 255")
    if world.play.is_dead():
        raise ValueError("the player must be alive")

    npc = world.play.goto_object(command, args, entry, ("unit",), 3.5, 90.0, 15.0,
                                 pred=lambda obj: obj.alive() and bool(obj.u32(npc_flags) & BANKER_FLAG))
    if npc is None:
        raise ValueError("banker is no longer visible")
    _open(world, encode, npc)
    if listing:
        items = [dict(inventory.describe_item(world, guid, item_entry, count), bag=b, slot=s)
                 for b, s, guid, item_entry, count in world.play.bank_inventory()]
        emit_data(world, "bank_list", {"banker_entry": entry, "banker_guid": str(npc.guid),
                                      "main_slots": len(inventory.BANK_SLOTS), "items": items})
    else:
        emit_data(world, "bank_move", dict(_move(world, command, bag, slot), banker_entry=entry))
