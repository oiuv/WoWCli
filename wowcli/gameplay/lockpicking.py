"""Use the rogue's native Pick Lock spell on an owned lockbox or visible chest."""

import math
import struct
from time import monotonic

from wowcli.gameplay import inventory, loot
from wowcli.gameplay.transport_deck import interaction_distance
from wowcli.session import emit_data


PICK_LOCK = 1804
LOCKPICK_SKILL_TYPE = 1
ITEM_UNLOCKED = 0x04
CHEST_TYPE = 3
GO_LOCKED = 0x02
GO_BLOCKED = 0x01 | 0x04 | 0x10
REACH = 3.0
USAGE = "usage: lockpick item BAG SLOT|ITEM_GUID | go GUID [preview=1] [timeout=SECONDS]"


def _rank(world, lock_id):
    if not lock_id:
        return None, True
    try:
        ranks = [rank for kind, rank in world.client_catalog.lock_skills(lock_id)
                 if kind == LOCKPICK_SKILL_TYPE]
    except (OSError, ValueError, struct.error):
        return None, False
    return min(ranks, default=None), True


def _chest(obj):
    return obj is not None and obj.kind == "go" and obj.go_type == CHEST_TYPE and obj.position() is not None


def _world_target(world, obj):
    template = world.quest_discovery.game_objects.get(obj.entry) or {}
    lock_id = template.get("lock_id")
    rank, available = _rank(world, lock_id)
    return {"target": "go", "guid": str(obj.guid), "entry": obj.entry, "name": template.get("name"),
            "lock_id": lock_id, "required_rank": rank, "lock_data_available": available and lock_id is not None,
            "locked": bool(obj.go_flags & GO_LOCKED), "distance": round(interaction_distance(world, obj), 2),
            "position": obj.position(), "go_flags": obj.go_flags}


def list_chests(world, args):
    if len(args) > 1:
        raise ValueError("usage: locked-chests [RADIUS]")
    radius = float(args[0]) if args else 60.0
    if not math.isfinite(radius) or radius <= 0:
        raise ValueError("radius must be finite and positive")
    play, map_id = world.play, world.map_id
    if world.pos is None:
        return {"status": "unavailable", "map_id": map_id, "chests": []}
    candidates = [obj for obj in play.objs.values() if _chest(obj) and obj.go_flags & GO_LOCKED
                  and interaction_distance(world, obj) <= radius]
    world.quest_discovery.prime_givers(world, [("go", obj.entry) for obj in candidates])
    if world.play is not play or world.map_id != map_id or world.pos is None:
        return {"status": "position_changed", "map_id": world.map_id, "chests": []}
    rows = [_world_target(world, obj) for obj in candidates if play.objs.get(obj.guid) is obj
            and _chest(obj) and obj.go_flags & GO_LOCKED and interaction_distance(world, obj) <= radius]
    return {"status": "ready", "map_id": map_id, "chests": sorted(rows, key=lambda row: row["distance"])}


def _bag_target(world, writer, player, flags_field, args):
    bag, slot, guid, entry, _ = inventory.find_carried(player, args)
    world.item_templates.fetch(world, writer, [(guid, entry)])
    template = world.item_templates.records[entry]

    def current():
        if not any(row[:4] == (bag, slot, guid, entry) for row in player.inventory()):
            return None
        obj = player.objs.get(guid)
        return obj if obj is not None and obj.entry == entry else None

    obj = current()
    rank, available = _rank(world, template.lock_id)
    result = {"target": "item", "guid": str(guid), "entry": entry, "name": template.name, "bag": bag, "slot": slot,
              "lock_id": template.lock_id, "required_rank": rank, "lock_data_available": available,
              "locked": bool(template.lock_id and obj is not None and not obj.u32(flags_field) & ITEM_UNLOCKED)}
    if obj is None:
        return dict(result, status="target_unavailable"), None
    if not template.flags & loot.HAS_LOOT or obj.u32(flags_field) & inventory.WRAPPED:
        return dict(result, status="not_lockbox"), None
    return result, current


def _status(world, target):
    if not target["lock_data_available"]:
        return "lock_data_unavailable"
    if not target["locked"]:
        return "already_unlocked" if target["lock_id"] else "not_locked"
    if target["required_rank"] is None:
        return "different_lock"
    if target.get("go_flags", 0) & GO_BLOCKED:
        return "unavailable"
    if PICK_LOCK not in world.play.known_spells:
        return "spell_not_known"
    return "ready"


def _attempt(world, player, result, current, deadline, flags_field):
    guid = int(result["guid"])
    is_item = result["target"] == "item"
    state = world.loot_state

    def locked(obj):
        return not obj.u32(flags_field) & ITEM_UNLOCKED if is_item else bool(obj.go_flags & GO_LOCKED)

    if monotonic() >= deadline:
        return "timed_out"
    if not is_item and result["distance"] > REACH:
        def position():
            obj = current()
            return obj.position() if obj is not None and locked(obj) and not obj.go_flags & GO_BLOCKED else None

        if player.walk_to(position, REACH, "lockpick", ["go", str(guid)],
                          timeout=max(0., deadline - monotonic()), stuck_s=10.0, fail="return") != "ok":
            return "approach_failed"

    obj = current()
    if obj is None:
        return "target_unavailable"
    if not locked(obj):
        return "already_unlocked"
    if not is_item and (obj.go_flags & GO_BLOCKED or interaction_distance(world, obj) > REACH + .2):
        return "unavailable"
    if state.windows or state.pending_windows:
        return "loot_pending"
    remaining = deadline - monotonic()
    if remaining <= 0:
        return "timed_out"
    if not is_item:
        state.request(guid)
    try:
        if is_item:
            cast = world.casts.run(world, PICK_LOCK, None, remaining, item_target=guid, check_cooldown=True)
        else:
            cast = world.casts.run(world, PICK_LOCK, guid, remaining, check_cooldown=True)
        result.update(request_sent=cast["status"] != "cooldown", cast_status=cast["status"])
        if cast["status"] in ("rejected", "cooldown"):
            if cast.get("reason_name"):
                result["reason"] = cast["reason_name"]
            return cast["status"]

        def observed():
            obj = current()
            if is_item:
                return obj is None or not locked(obj)
            return any(window["source_guid"] == guid for window in state.windows.values())

        wait = max(0., deadline - monotonic())
        player._wait(observed, wait if is_item else min(2., wait))
        obj = current()
        sources = {window["source_guid"] for window in state.windows.values()}
        if not is_item and guid in sources:
            result["loot_source_guid"] = str(guid)
            result["locked"] = locked(obj) if obj is not None else None
            return "loot_open"
        if obj is None:
            result["locked"] = None
            return "target_unavailable"
        result["locked"] = locked(obj)
        return "unconfirmed" if result["locked"] else "unlocked"
    finally:
        if state.requested == guid and not state.windows:
            state.clear_windows()


def execute(world, writer, flags_field, verb, args, positional, options):
    if verb == "locked-chests":
        emit_data(world, "locked_chests", list_chests(world, args))
        return
    if (not positional or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    kind, *tokens = positional
    if kind not in ("item", "go") or len(tokens) not in ((1, 2) if kind == "item" else (1,)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", 30))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    deadline = monotonic() + timeout
    player, map_id, character = world.play, world.map_id, world.char_guid
    preview = "preview" in options

    def same_character():
        return world.play is player and world.char_guid == character and world.map_id == map_id

    if player.me() is None or player.is_dead():
        emit_data(world, "lockpick_result", {"status": "character_unavailable", "request_sent": False})
        return
    if kind == "item":
        result, find = _bag_target(world, writer, player, flags_field, tokens)
    else:
        guid = int(tokens[0], 16 if tokens[0].lower().startswith("0x") else 10)
        if not 0 < guid < 1 << 64:
            raise ValueError("expected a positive game object GUID")
        obj = player.objs.get(guid)
        if world.pos is None or not _chest(obj):
            emit_data(world, "lockpick_result", {"status": "target_unavailable", "guid": str(guid),
                                                 "request_sent": False, "preview": preview})
            return
        world.quest_discovery.prime_givers(world, [("go", obj.entry)])
        result = _world_target(world, obj) if same_character() and world.pos is not None else {"guid": str(guid)}

        def find():
            candidate = player.objs.get(guid)
            return obj if candidate is obj and _chest(candidate) else None

    def current():
        return find() if same_character() and find is not None else None

    result.update(spell_id=PICK_LOCK, preview=preview, request_sent=False)
    status = result.get("status")
    if not status:
        obj = current()
        status = _status(world, result) if obj is not None and "lock_id" in result else "target_unavailable"
    if status == "ready" and not preview:
        status = _attempt(world, player, result, current, deadline, flags_field)
        if kind == "go":
            obj = current()
            result["go_flags"] = obj.go_flags if obj is not None else None
            result["locked"] = bool(obj.go_flags & GO_LOCKED) if obj is not None else None
            result["distance"] = (round(interaction_distance(world, obj), 2)
                                  if obj is not None and world.pos is not None else None)
    emit_data(world, "lockpick_result", dict(result, status=status))
