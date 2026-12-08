"""Move and split stacks within the character's carried inventory."""

import struct
from typing import NamedTuple

from wowcli.gameplay import inventory
from wowcli.session import emit_data


SPLIT_ITEM = 0x02EC
COMMANDS = {"item-move", "item-split"}


class Stack(NamedTuple):
    guid: int
    entry: int
    count: int


def _slots(player):
    return {(bag, slot): Stack(guid, entry, count)
            for bag, slot, guid, entry, count in player.inventory()}


def _same_instance(first, second):
    return first is not None and second is not None and first[:2] == second[:2]


def _observe_move(source, destination, source_after, destination_after):
    if source == destination_after and destination == source_after:
        return {"operation": "swap" if destination else "move", "moved_count": source.count}
    if not _same_instance(destination, destination_after) or source.entry != destination.entry:
        return None
    if source_after is not None and not _same_instance(source, source_after):
        return None
    decrease = source.count - (source_after.count if source_after else 0)
    increase = destination_after.count - destination.count
    if decrease > 0 and decrease == increase:
        return {"operation": "merge", "moved_count": increase}
    return None


def _observe_split(before, after, source, count):
    original, remaining = before[source], after.get(source)
    if not _same_instance(original, remaining) or original.count - remaining.count != count:
        return None

    entry = original.entry
    if sum(stack.count for stack in before.values() if stack.entry == entry) != sum(
        stack.count for stack in after.values() if stack.entry == entry
    ):
        return None

    allocations = []
    for (bag, slot), stack in after.items():
        if (bag, slot) == source or stack.entry != entry:
            continue
        old = before.get((bag, slot))
        previous = old.count if old and old.entry == entry else 0
        if stack.count > previous:
            allocations.append({"bag": bag, "slot": slot, "added_count": stack.count - previous})
    if sum(row["added_count"] for row in allocations) == count:
        return {"operation": "split", "moved_count": count, "destinations": allocations}
    return None


def _split_packet(source, destination, count):
    source_bag, source_slot = source
    dest_bag, dest_slot = destination
    return struct.pack("<BIBBB", source_bag, count, dest_bag, source_slot, dest_slot)


def _describe_position(world, pos, before, after):
    return {"bag": pos[0], "slot": pos[1],
            "before": inventory.describe_item(world, *before) if before else None,
            "after": inventory.describe_item(world, *after) if after else None}


def execute(world, command, args):
    splitting = command == "item-split"
    if len(args) != (5 if splitting else 4):
        raise ValueError(f"usage: {command} SOURCE_BAG SOURCE_SLOT DEST_BAG DEST_SLOT"
                         + (" COUNT" if splitting else ""))

    player = world.play
    if player.me() is None:
        raise ValueError("player state has not arrived yet")
    source = tuple(int(value) for value in args[:2])
    destination = tuple(int(value) for value in args[2:4])
    if source == destination:
        raise ValueError("source and destination must be different slots")
    for bag, slot in (source, destination):
        if slot not in player.carried_slot_range(bag):
            raise ValueError(f"bag {bag}, slot {slot} is outside the carried inventory")

    before = _slots(player)
    item, target = before.get(source), before.get(destination)
    if item is None:
        raise ValueError(f"no item at bag {source[0]}, slot {source[1]}")
    if not item.entry or (target is not None and not target.entry):
        raise ValueError("item details have not arrived from the realm")

    count = None
    if splitting:
        count = int(args[4])
        if not 0 < count < item.count:
            raise ValueError(f"split count must be between 1 and {item.count - 1}" if item.count > 1
                             else "the source stack must contain at least two items")
        if target and target.entry != item.entry:
            raise ValueError("split destination holds a different item")
        opcode, body = SPLIT_ITEM, _split_packet(source, destination, count)
    else:
        opcode, body = inventory.SWAP_ITEM, inventory.swap_packet(source, destination)

    after, observation = before, None

    def changed():
        nonlocal after, observation
        after = _slots(player)
        if splitting:
            observation = _observe_split(before, after, source, count)
        else:
            observation = _observe_move(item, target, after.get(source), after.get(destination))
        return observation is not None

    outcome = inventory.send_move(world, opcode, body, item.guid, changed, 5.0, "moved")
    emit_data(world, "inventory_move", {
        "command": command,
        "source": _describe_position(world, source, item, after.get(source)),
        "destination": _describe_position(world, destination, target, after.get(destination)),
        "requested_count": count,
        **outcome,
        **(observation or {}),
    })
