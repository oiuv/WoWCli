"""Apply a single destruction budget to one or more carried item stacks."""

import math
import struct

from wowcli.gameplay import inventory
from wowcli.session import emit_data


DESTROY_ITEM = 0x0026
INDESTRUCTIBLE = 0x20
USAGE = "usage: destroy ITEM_ENTRY [count=N] [guid=ITEM_GUID] [preview=1]"


def _parse(args, pos, options):
    if (len(pos) != 1 or len(args) != 1 + len(options) or not pos[0].isdecimal()
            or not 0 < int(pos[0]) <= 0xFFFFFFFF or options.get("preview", "0") not in ("0", "1")
            or options.keys() - {"count", "guid", "preview", "onlyif", "timeout"}):
        raise ValueError(USAGE)
    count = options.get("count")
    if count is not None and (not count.isdecimal() or not 0 < int(count) <= 0x7FFFFFFF):
        raise ValueError("count must be a positive integer")
    guid = options.get("guid")
    if guid is not None:
        try:
            guid = int(guid, 16 if guid.lower().startswith("0x") else 10)
        except ValueError:
            raise ValueError(USAGE) from None
        if not 0 < guid < 1 << 64:
            raise ValueError(USAGE)
    return int(pos[0]), int(count) if count else None, guid, options.get("preview") == "1"


def _destroy_stack(world, stack, amount, timeout):
    bag, slot, guid, entry, size = stack
    player = world.play
    before = player.item_count(entry)

    def confirmed():
        after = next((row for row in player.inventory() if row[2] == guid), None)
        expected = (*stack[:4], size - amount) if size > amount else None
        return after == expected and before - player.item_count(entry) == amount

    # A zero count would destroy the entire stack on this realm.
    packet = struct.pack("<iBB", amount, slot, bag)
    return inventory.send_move(world, DESTROY_ITEM, packet, guid, confirmed, timeout, "destroyed")


def execute(world, writer, args, pos, options):
    entry, requested, guid, preview = _parse(args, pos, options)
    timeout = float(options.get("timeout", 5))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive and finite")
    player = world.play
    if player.me() is None:
        raise ValueError("wait for the character")
    stacks = [row for row in player.inventory() if row[3] == entry and (guid is None or row[2] == guid)]
    if guid is not None and not stacks:
        raise ValueError("no carried item matches both entry and GUID")
    if any(not 0 < row[4] <= 0x7FFFFFFF for row in stacks):
        raise ValueError("wait for valid stack sizes")
    available = sum(row[4] for row in stacks)
    remaining = requested if requested is not None else available
    if remaining > available:
        raise ValueError(f"requested {remaining} items but only {available} available")
    if stacks:
        world.item_templates.fetch(world, writer, [(stacks[0][2], entry)])
        template = world.item_templates.records[entry]
        if template.flags & INDESTRUCTIBLE:
            raise ValueError(f"item {entry} cannot be destroyed")

    result = {"entry": entry, "name": template.name if stacks else None, "preview": preview,
              "requested_count": remaining, "destroyed_count": 0, "stacks": [],
              "status": "preview" if preview else "empty"}
    for stack in sorted(stacks, key=lambda row: row[4]):
        bag, slot, item_guid, _, size = stack
        if not remaining:
            break
        amount = min(remaining, size)
        row = {"guid": str(item_guid), "bag": bag, "slot": slot, "before": size, "count": amount}
        result["stacks"].append(row)
        if stack not in player.inventory():
            result["status"] = row["status"] = "inventory_changed"
            break
        if not preview:
            row.update(_destroy_stack(world, stack, amount, timeout))
            result["status"] = row["status"]
            if row["status"] != "destroyed":
                break
            result["destroyed_count"] += amount
        remaining -= amount
    result["remaining_count"] = player.item_count(entry)
    emit_data(world, "item_destroy", result)
    return result
