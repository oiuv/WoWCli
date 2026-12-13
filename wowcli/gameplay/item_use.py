"""Use an observed item and report the realm's response and inventory change."""

import math

from wowcli.gameplay import inventory, targeting
from wowcli.gameplay.casting import ground_destination
from wowcli.gameplay.flight_route import MAP_COORD_LIMIT
from wowcli.session import emit_data


USAGE = "usage: use-item-confirm BAG SLOT [NAME_OR_GUID|self|at=X,Y,Z] [timeout=SECONDS]"


def _item_at(world, bag, slot, equipment_field):
    if bag == inventory.BACKPACK and slot < len(inventory.GEAR_NAMES):
        guid = inventory.equipment_slots(world.play, equipment_field).get(slot)
        item = world.play.objs.get(guid)
        if item is not None and item.entry:
            return guid, item.entry, True
    else:
        for item_bag, item_slot, guid, entry, _ in world.play.inventory():
            if (item_bag, item_slot) == (bag, slot) and entry:
                return guid, entry, False
    raise ValueError("no loaded item at the requested bag and slot")


def _inventory_rejection(world, guid):
    failure = world.inventory_failure
    if failure and failure[0] and (guid in failure[1] or failure[1] == (0, 0)):
        return dict(inventory.failure_details(failure[0]), status="rejected")
    return None


def resolve_use(world, token, coordinates):
    """Resolve a visible unit or object, keeping ground targeting mutually exclusive."""
    if token is not None:
        if coordinates is not None:
            raise ValueError("choose either a target or a ground position")
        target = targeting.resolve(world, token)
        if not target:
            raise ValueError("could not resolve item target")
        obj = world.play.objs.get(target)
        if target != world.char_guid and (obj is None or obj.kind not in {"unit", "player", "go"}
                                          or obj.position() is None):
            raise ValueError("target GUID is outside the client's current view")
        return target, None
    if coordinates is None:
        return None, None
    dest = ground_destination(coordinates)
    if any(abs(value) > MAP_COORD_LIMIT for value in dest):
        raise ValueError("item destination outside the map")
    return None, dest


def execute(world, equipment_field, args, options):
    if len(args) not in (2, 3) or options.keys() - {"at", "timeout"}:
        raise ValueError(USAGE)
    bag, slot = map(int, args[:2])
    if not 0 <= bag <= 255 or not 0 <= slot <= 255:
        raise ValueError("bag and slot must fit in one byte")
    timeout = float(options.get("timeout", 15))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("item use timeout must be finite and positive")

    target, dest = resolve_use(world, args[2] if len(args) == 3 else None, options.get("at"))
    guid, entry, equipped = _item_at(world, bag, slot, equipment_field)
    result = confirm(world, bag, slot, guid, entry, timeout=timeout, equipped=equipped,
                     target_guid=target, dest=dest)
    emit_data(world, "item_use_result", result)


def confirm(world, bag, slot, guid, entry, *, timeout, equipped=False, target_guid=None, dest=None):
    initial_count = world.play.item_count(entry)
    active = world.play.combat.blocking_cooldown(world.char_guid, item_id=entry)
    sequence = None
    if active:
        result = {"status": "cooldown", "cooldown": active}
    else:
        world.inventory_failure = None
        with world.casts.expect(item_guid=guid) as sequence:
            if target_guid is None and dest is None:
                world.use_item(bag, slot, guid, sequence=sequence)
            else:
                world.play.use_item_target(bag, slot, guid, target_guid=target_guid, dest=dest, sequence=sequence)
            world.play._wait(lambda: world.casts.result is not None or _inventory_rejection(world, guid), timeout)
            result = world.casts.result or _inventory_rejection(world, guid)
            if result and result["status"] == "executed":
                world.play.combat.observe_item_cast(world.char_guid, entry, result["spell_id"], world.client_catalog)
                # The bag update can follow the cast confirmation.
                world.pump(0.5)

    remaining = world.play.item_count(entry)
    consumed = max(0, initial_count - remaining)
    if result is None:
        result = {"status": "consumed" if consumed else "timed_out"}
        if not consumed:
            estimates = world.play.combat.cooldown_snapshot(world.char_guid, item_id=entry)["estimated_items"]
            if estimates:
                result["estimated_cooldown"] = max(estimates, key=lambda row: row["remaining_ms"])
    if target_guid is not None:
        result = dict(result, requested_target_guid=str(target_guid))
    if dest is not None:
        result = dict(result, requested_destination=dest)
    summary = inventory.describe_item(world, guid, entry, initial_count)
    return dict(result, item_id=entry, item_guid=str(guid), name=summary["name"], bag=bag, slot=slot,
                equipped=equipped, cast_sequence=sequence, consumed=consumed, remaining_in_bags=remaining)
