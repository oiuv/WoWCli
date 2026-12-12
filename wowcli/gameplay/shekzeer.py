"""Dissonance Fields and resin traps in Grand Empress Shek'zeer's encounter."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 1009
BOSS, FIELD = 62837, 62847
POOL, BUBBLE, TRAP = 63730, 64383, 64351
GUARDS = {63591: "reaver", 64453: "windblade"}
CRY, CORRUPTED_FIELD, EYES, SERVANT, RETREAT = 123788, 126121, 123707, 123713, 125098
STICKY, GROWING, ARMED, TRAPPED = 124097, 124748, 125803, 125823
_IN_COMBAT = 0x00080000
_ENERGY = 3
_TRAP_RADIUS = 4.0
_USAGE = ("usage: shekzeer status | shelter [FIELD_GUID] | pickup [POOL_GUID] | merge ALLY | "
          "deposit [RESIN_GUID] | lure GUARD_GUID [TRAP_GUID] (actions accept timeout=SECONDS)")


def _auras(world, guid):
    return {row["spell_id"]: row for _, row in world.play.combat.auras.get(guid, {}).values()}


def _has(world, guid, spell):
    return spell in _auras(world, guid)


def _own(world, spell):
    return _has(world, world.char_guid, spell)


def _stacks(world, guid, spell):
    return _auras(world, guid).get(spell, {}).get("stacks_or_charges", 0)


def _available(world):
    play = world.play
    return (world.map_id == MAP_ID and world.pos is not None and play.pending_worldport is None
            and not (play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()
                     or _own(world, SERVANT)))


def _units(world, entries):
    return [obj for entry in entries for obj in world.play.objects_of(entry, ("unit",)) if obj.alive()]


def _visible(world, guid, kind):
    obj = world.play.objs.get(guid)
    return obj if obj is not None and obj.kind == kind and obj.alive() else None


def _select(world, candidates, guid):
    rows = [obj for obj in candidates if guid is None or obj.guid == guid]
    return min(rows, key=lambda obj: (math.dist(world.pos, obj.position()), obj.guid), default=None)


def _party(world):
    group = world.party.group or {}
    party = {world.char_guid: world.char_name}
    party.update((int(row["guid"]), row["name"]) for row in group.get("members", ()))
    return party


def _position(world, guid, kind="unit"):
    if guid == world.char_guid and kind == "player":
        return world.pos
    obj = _visible(world, guid, kind)
    return obj.position() if obj is not None else None


def _trap_ready(world, obj):
    return _has(world, obj.guid, ARMED)


def _bubbles(world):
    return [obj for obj in _units(world, (BUBBLE,)) if not _trap_ready(world, obj)]


def _traps(world):
    return [obj for obj in _units(world, (BUBBLE, TRAP)) if _trap_ready(world, obj)]


def _view(obj):
    return {"guid": str(obj.guid), "position": obj.position()}


def _status(world, target_field):
    boss = _select(world, _units(world, (BOSS,)), None)
    boss_row = None
    if boss is not None:
        target = boss.u64(target_field)
        boss_row = dict(_view(boss), health=boss.health, max_health=boss.max_health,
                        in_combat=bool(boss.unit_flags & _IN_COMBAT), target_guid=str(target) if target else None,
                        energy=world.play.combat.power.get(boss.guid, {}).get(_ENERGY),
                        retreated=_has(world, boss.guid, RETREAT))
    party = []
    for guid, name in _party(world).items():
        point = _position(world, guid, "player")
        if point is None:
            continue
        party.append({"guid": str(guid), "name": name, "position": point, "eyes": _stacks(world, guid, EYES),
                      "servant": _has(world, guid, SERVANT), "cry_of_terror": _has(world, guid, CRY),
                      "carrying_resin": _has(world, guid, STICKY)})
    guards = []
    for obj in _units(world, GUARDS):
        target = obj.u64(target_field)
        guards.append(dict(_view(obj), role=GUARDS[obj.entry], health=obj.health,
                           target_guid=str(target) if target else None, trapped=_has(world, obj.guid, TRAPPED)))
    return {"boss": boss_row, "party": party, "cry_of_terror": _own(world, CRY), "carrying_resin": _own(world, STICKY),
            "fields": [dict(_view(obj), health=obj.health, max_health=obj.max_health,
                            corrupted=_has(world, obj.guid, CORRUPTED_FIELD),
                            distance=round(math.dist(world.pos, obj.position()), 2))
                       for obj in _units(world, (FIELD,))],
            "resin_pools": [_view(obj) for obj in _units(world, (POOL,))],
            "bubbling_resin": [dict(_view(obj), stacks=_stacks(world, obj.guid, GROWING)) for obj in _bubbles(world)],
            "traps": [_view(obj) for obj in _traps(world)], "guards": guards}


def _move(world, at, distance, action, blocked, remaining):
    point = at()
    if point is None or blocked():
        return "unavailable"
    if math.dist(world.pos, point) <= distance:
        return "held_position"
    return world.play.walk_to(at, distance, "shekzeer", [action], timeout=remaining(),
                              abort_fn=blocked, fail="return", require_path=True, allow_ground_links=False)


def _shelter(world, guid, remaining):
    if not _own(world, CRY):
        return {"status": "no_cry_of_terror"}
    field = _select(world, _units(world, (FIELD,)), guid)
    if field is None:
        return {"status": "field_unavailable"}

    def at():
        return _position(world, field.guid)

    movement = _move(world, at, 4.5, "shelter", lambda: not _available(world) or not _own(world, CRY), remaining)
    point = at()
    if not _own(world, CRY):
        status = "cry_ended"
    elif not _available(world) or point is None:
        status = "field_unavailable"
    else:
        status = "inside_field" if math.dist(world.pos, point) <= 5.0 else "field_unreachable"
    return {"field_guid": str(field.guid), "movement": movement, "status": status}


def _pickup(world, guid, remaining):
    if _own(world, STICKY):
        return {"status": "already_carrying_resin"}
    pool = _select(world, _units(world, (POOL,)), guid)
    if pool is None:
        return {"status": "resin_pool_unavailable"}

    def picked():
        return _available(world) and _own(world, STICKY) and pool.guid not in world.play.objs

    movement = _move(world, lambda: _position(world, pool.guid), 0.9, "pickup",
                     lambda: not _available(world) or _own(world, STICKY), remaining)
    world.play._wait(lambda: not _available(world) or picked(), min(4.0, remaining()), step=0.1)
    return {"pool_guid": str(pool.guid), "movement": movement,
            "status": "resin_picked_up" if picked() else "pickup_unconfirmed"}


def _merge(world, label, remaining):
    if not _own(world, STICKY):
        return {"status": "not_carrying_resin"}
    other = next((guid for guid, name in _party(world).items() if guid != world.char_guid
                  and (label == str(guid) or name and label.casefold() == name.casefold())), None)
    if other is None or _position(world, other, "player") is None or not _has(world, other, STICKY):
        return {"status": "resin_ally_unavailable"}
    existing = {obj.guid for obj in _bubbles(world)}

    def formed():
        point = _position(world, other, "player")
        if not _available(world) or point is None or _own(world, STICKY) or _has(world, other, STICKY):
            return None
        rows = [obj for obj in _bubbles(world) if obj.guid not in existing and math.dist(point, obj.position()) <= 4]
        return rows[0] if len(rows) == 1 else None

    movement = _move(world, lambda: _position(world, other, "player"), 0.8, "merge",
                     lambda: not _available(world) or not _own(world, STICKY) or not _has(world, other, STICKY), remaining)
    world.play._wait(lambda: not _available(world) or formed() is not None, min(3.0, remaining()), step=0.1)
    bubble = formed()
    return {"ally_guid": str(other), "resin_guid": str(bubble.guid) if bubble else None, "movement": movement,
            "status": "resin_merged" if bubble else "merge_unconfirmed"}


def _deposit(world, guid, remaining):
    if not _own(world, STICKY):
        return {"status": "not_carrying_resin"}
    bubble = _select(world, _bubbles(world), guid)
    if bubble is None:
        return {"status": "bubbling_resin_unavailable"}
    old = _stacks(world, bubble.guid, GROWING)
    point = bubble.position()
    existing = {obj.guid for obj in _traps(world)}

    def receipt():
        if not _available(world) or _own(world, STICKY):
            return None
        trap = next((obj for obj in _traps(world)
                     if obj.guid not in existing and math.dist(point, obj.position()) <= 2.0), None)
        if trap is not None:
            return {"status": "trap_armed", "trap_guid": str(trap.guid)}
        stacks = _stacks(world, bubble.guid, GROWING)
        return {"status": "resin_deposited", "stacks": stacks} if stacks > old else None

    movement = _move(world, lambda: _position(world, bubble.guid), 2.5, "deposit",
                     lambda: not _available(world) or not _own(world, STICKY) or _trap_ready(world, bubble), remaining)
    world.play._wait(lambda: not _available(world) or receipt() is not None, min(3.0, remaining()), step=0.1)
    return dict(receipt() or {"status": "deposit_unconfirmed"}, resin_guid=str(bubble.guid), movement=movement)


def _lure(world, guard_guid, trap_guid, target_field, remaining):
    guard = _select(world, _units(world, GUARDS), guard_guid)
    trap = _select(world, _traps(world), trap_guid)
    if guard is None or trap is None:
        return {"status": "guard_unavailable" if guard is None else "trap_unavailable"}
    result = {"guard_guid": str(guard.guid), "trap_guid": str(trap.guid)}
    if _has(world, guard.guid, TRAPPED):
        return dict(result, status="guard_already_trapped")

    def pursuing():
        current = _visible(world, guard.guid, "unit")
        return current is not None and current.u64(target_field) == world.char_guid

    def trapped():
        current = _visible(world, guard.guid, "unit")
        if current is None or not _has(world, guard.guid, TRAPPED):
            return False
        point = current.position()
        # The area spell extends its radius by the target's combat reach.
        return point is not None and math.dist(point, center) <= _TRAP_RADIUS + current.combat_reach

    if not pursuing():
        return dict(result, status="guard_not_targeting_character")
    center = trap.position()
    origin = guard.position()
    dx, dy = center[0] - origin[0], center[1] - origin[1]
    distance = math.hypot(dx, dy)
    if distance <= 1.0:
        waypoint = world.pos
    else:
        waypoint = (center[0] + dx * 6.0 / distance, center[1] + dy * 6.0 / distance, center[2])

    def blocked():
        return not _available(world) or trapped() or not pursuing() or not _trap_ready(world, trap)

    movement = _move(world, lambda: waypoint, 1.0, "lure", blocked, remaining)
    # The server can clear the guard's target before its aura update arrives.
    world.play._wait(lambda: not _available(world) or trapped() or _visible(world, guard.guid, "unit") is None,
                     min(6.0, remaining()), step=0.1)
    confirmed = _available(world) and trapped()
    if confirmed and movement == "abort":
        movement = "stopped_at_trap"
    return dict(result, movement=movement, status="guard_trapped" if confirmed else "trap_unconfirmed")


def _guid(text):
    if not text.isascii() or not text.isdecimal() or not 0 < int(text) < 1 << 64:
        raise ValueError(_USAGE)
    return int(text)


def _parse(args):
    args = list(args)
    timeout = None
    if args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(_USAGE)
    if args == ["status"] and timeout is None:
        return "status", None, None, 0.0
    if not args:
        raise ValueError(_USAGE)
    action = args[0]
    target = trap = None
    if action in ("shelter", "pickup", "deposit") and len(args) in (1, 2):
        target = _guid(args[1]) if len(args) == 2 else None
    elif action == "merge" and len(args) == 2:
        target = str(_guid(args[1])) if args[1].isdecimal() else args[1]
    elif action == "lure" and len(args) in (2, 3):
        target = _guid(args[1])
        trap = _guid(args[2]) if len(args) == 3 else None
    else:
        raise ValueError(_USAGE)
    return action, target, trap, 20.0 if timeout is None else timeout


def execute(world, args, target_field):
    action, target, trap, timeout = _parse(args)
    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    else:
        if action == "status":
            result = {"status": "inside"}
        elif not _available(world):
            result = {"status": "character_unavailable"}
        else:
            deadline = time.monotonic() + timeout

            def remaining():
                return max(0.0, deadline - time.monotonic())

            if action == "shelter":
                result = _shelter(world, target, remaining)
            elif action == "pickup":
                result = _pickup(world, target, remaining)
            elif action == "merge":
                result = _merge(world, target, remaining)
            elif action == "deposit":
                result = _deposit(world, target, remaining)
            else:
                result = _lure(world, target, trap, target_field, remaining)
        if world.map_id == MAP_ID and world.pos is not None:
            result = dict(_status(world, target_field), **result)
    emit_data(world, "shekzeer_result", dict(result, action=action, map_id=world.map_id))
