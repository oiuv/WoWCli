"""Use an observed item and report the realm's response and inventory change."""

import math
import time

from wowcli.gameplay import auras, inventory, npc_approach, targeting
from wowcli.gameplay.casting import ground_destination
from wowcli.gameplay.flight_route import MAP_COORD_LIMIT
from wowcli.session import ActionDeadlineExceeded, emit_data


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


def confirm(world, bag, slot, guid, entry, *, timeout=None, deadline=None,
            equipped=False, target_guid=None, dest=None):
    """Use one deadline for the cast reply and any following bag updates."""
    if (timeout is None) == (deadline is None):
        raise ValueError("provide one item confirmation timeout or deadline")
    if deadline is None:
        deadline = time.monotonic() + timeout
    initial_count = world.play.item_count(entry)
    active = world.play.combat.blocking_cooldown(world.char_guid, item_id=entry)
    sequence = None
    expired = False
    if active:
        result = {"status": "cooldown", "cooldown": active}
    elif time.monotonic() >= deadline:
        result = {"status": "timed_out"}
    else:
        world.inventory_failure = None
        with world.casts.expect(item_guid=guid) as sequence:
            if target_guid is None and dest is None:
                world.use_item(bag, slot, guid, sequence=sequence)
            else:
                world.play.use_item_target(bag, slot, guid, target_guid=target_guid, dest=dest, sequence=sequence)
            try:
                remaining = max(0.0, deadline - time.monotonic())
                world.play._wait(lambda: world.casts.result is not None or _inventory_rejection(world, guid),
                                 remaining)
            except ActionDeadlineExceeded:
                # pump() checks the deadline after it has decoded the last batch.
                expired = True
            result = world.casts.result or _inventory_rejection(world, guid)
            if result and result["status"] == "executed":
                world.play.combat.observe_item_cast(world.char_guid, entry, result["spell_id"], world.client_catalog)
                # A bag update can follow the cast within the same reply window.
                remaining = min(0.5, deadline - time.monotonic())
                if not expired and remaining > 0:
                    try:
                        world.pump(remaining)
                    except ActionDeadlineExceeded:
                        expired = True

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
    if expired:
        result = dict(result, budget_expired=True)
    return dict(result, item_id=entry, item_guid=str(guid), name=summary["name"], bag=bag, slot=slot,
                sent=sequence is not None,
                equipped=equipped, cast_sequence=sequence, consumed=consumed, remaining_in_bags=remaining)


def parse_aura_filter(args, options):
    keys = {"aura", "without-aura"}
    if not options.keys() & keys:
        return None
    if (not options.get("on", "").startswith("npc:")
            or sum(arg.partition("=")[0] in keys for arg in args) != 1):
        raise ValueError("use on=npc:ENTRY with either aura=ID or without-aura=ID")
    without = "without-aura" in options
    spell = int(options["without-aura" if without else "aura"])
    if not 0 < spell < 1 << 32:
        raise ValueError("expected a positive aura spell ID")
    return spell, without


def approaches_object(options):
    return "on" in options or options.get("at", "").startswith(("go:", "npc:"))


def approach(world, args, options, timeout, stuck, quest, item, aura_filter, requested, *, verb="use-item"):
    """Approach one spawn by entry, either as a direct target or a ground marker."""
    play = world.play
    ground = "at" in options
    spec = options["at" if ground else "on"]
    kind, _, entry = spec.rpartition(":")
    kinds = {"go": ("go",), "npc": ("unit",), "": ("unit", "go")}
    if kind not in kinds:
        raise ValueError("expected an entry, npc:ENTRY or go:ENTRY")
    entry = int(entry)
    radius = float(options.get("range", 5.0))
    if not 0 < entry < 1 << 32 or not math.isfinite(radius) or radius <= 0:
        raise ValueError("expected a positive entry and range")
    key = ("use-item", "at", entry) if ground else ("use-item", entry)
    # A previously rejected NPC may now have the required aura.
    failed = play.used_targets.get(("use-item-failed", entry), set()) if not aura_filter and not requested else ()
    metadata = {}
    dead = options.get("dead") == "1"
    max_dz = float(options["maxdz"]) if "maxdz" in options else None

    def eligible(obj):
        if obj.guid in failed or (obj.kind != "go" and obj.alive() == dead):
            return False
        if aura_filter and not auras.filter_unit(world, obj.guid, metadata, *aura_filter)[0]:
            return False
        return max_dz is None or (obj.position() and world.pos and abs(obj.position()[2] - world.pos[2]) <= max_dz)

    fresh = options.get("fresh", "0" if aura_filter else "1") != "0"
    play.gone_ok = not ground and options.get("fail") == "ok"
    try:
        obj = play.goto_object(verb, args, entry, kinds[kind], radius, timeout, stuck, quest=quest,
                               pred=None if ground else eligible, target_guid=requested,
                               fresh_key=key if fresh and not requested else None)
    finally:
        play.gone_ok = False
    if obj is None:
        return None, None
    if (requested and obj.guid != requested) or (not ground and (requested or aura_filter) and not eligible(obj)):
        if verb == "quest-use":
            return None, None
        emit_data(world, "item_use_result", {"status": "target_changed", "requested_target_guid": str(obj.guid),
                                              "item_id": item, "target_entry": entry, "sent": False})
        if options.get("fail") == "ok":
            return None, None
        play.stuck("use-item", args, f"target-changed entry={entry} guid={obj.guid}", quest)
    if not ground:
        play.face(obj.position())
        return obj.guid, None
    # Aim above a deposit's origin so its own model does not block line of sight.
    x, y, z = obj.position()
    dest = (x, y, z + float(options.get("lift", 2.0)))
    play.face(dest)
    return None, dest


def _failure(result):
    if result["status"] == "cooldown":
        return "item-cooldown"
    if result["status"] != "rejected":
        return None
    if "inventory_error" in result:
        return "inventory-error=%d(%s)" % (result["inventory_error"], result["inventory_reason"])
    return "cast-failed result=%d(%s)" % (result["reason"], result["reason_name"])


def use_carried(world, args, positional, options, timeout, stuck, quest):
    """Use a carried item by entry with optional approach and a matched response."""
    play = world.play
    if not positional or len(positional) - 1 + len(options.keys() & {"on", "at", "self"}) > 1:
        raise ValueError("usage: use-item ITEM_ENTRY [TARGET|self|on=ENTRY|at=X,Y,Z] [wait=SECONDS]")
    aura_filter = parse_aura_filter(args, options)
    requested = npc_approach.exact_guid(args, options)
    if requested and not approaches_object(options):
        raise ValueError("guid requires on=ENTRY or at=npc:ENTRY or at=go:ENTRY")
    entry = int(positional[0])
    wait = float(options.get("wait", 1.5))
    if not math.isfinite(wait) or wait <= 0:
        raise ValueError("item wait must be finite and positive")
    found = play.find_item(entry)
    if not found:
        play.stuck("use-item", args, f"item-not-in-bags item={entry}", quest)
    bag, slot, guid = found
    guided = approaches_object(options)
    if guided:
        target, dest = approach(world, args, options, timeout, stuck, quest, entry, aura_filter, requested)
        if target is None and dest is None:
            play.ok("use-item", args, "target-unavailable" if aura_filter else "target-gone")
            return
    else:
        token = "self" if "self" in options else positional[1] if len(positional) == 2 else None
        target, dest = resolve_use(world, token, options.get("at"))
        if dest:
            play.walk_to(lambda: dest, float(options.get("range", 5.0)), "use-item", args,
                         timeout=timeout, stuck_s=stuck, quest=quest)
    if (guided or dest is not None) and play.find_item(entry) != found:
        emit_data(world, "item_use_result", {"status": "inventory_changed", "sent": False, "item_id": entry,
                                             "item_guid": str(guid), "bag": bag, "slot": slot})
        if options.get("fail") != "ok":
            play.stuck("use-item", args, f"inventory-changed item={entry}", quest)
        play.ok("use-item", args, "inventory-changed")
        return
    if guided:
        world.check_action_budget()
    result = confirm(world, bag, slot, guid, entry, timeout=wait, target_guid=target, dest=dest)
    if requested:
        result["approach_guid"] = str(requested)
    if aura_filter:
        result["aura_filter"] = {"spell_id": aura_filter[0], "without": aura_filter[1]}
    emit_data(world, "item_use_result", result)
    failure = _failure(result)
    if failure and "on" in options and not aura_filter and result.get("reason_name") == "BAD_TARGETS":
        on_entry = int(options["on"].rpartition(":")[2])
        play.used_targets.setdefault(("use-item-failed", on_entry), set()).add(target)
    if failure and options.get("fail") != "ok":
        play.stuck("use-item", args, failure, quest)
    play.ok("use-item", args, f"bag={bag} slot={slot} quest={play.quest_state_str(quest)} status={result['status']}")
