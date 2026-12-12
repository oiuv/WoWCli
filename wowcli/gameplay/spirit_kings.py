"""Observe and rescue party members during the Spirit Kings encounter."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 1008
KINGS = {60709: "qiang", 60710: "subetai", 60708: "meng", 60701: "zian"}
ARROW = 60958
EXIT = 213373
ACTIVATION_VISUAL = 118212
_APPROACH_RANGE = 2.5
PINNED, PINNED_DAMAGE, SHOUT = 118145, 118135, 117708
_IN_COMBAT = 0x00080000
_USAGE = ("usage: spirit-kings status | approach | wait-active qiang|subetai|meng|zian | "
          "wait-complete | free SPELL_ID [ALLY] | break-shout SPELL_ID ALLY [timeout=SECONDS]")


def _auras(world, guid):
    return {row["spell_id"] for _, row in world.play.combat.auras.get(guid, {}).values()}


def _pinned(world, guid):
    return bool({PINNED, PINNED_DAMAGE} & _auras(world, guid))


def _visible_player(world, guid):
    unit = world.play.objs.get(guid)
    return unit if unit is not None and unit.kind == "player" and unit.alive() else None


def _party(world):
    names = {world.char_guid: None}
    party = world.party.group
    if party:
        names.update((int(row["guid"]), row["name"]) for row in party["members"])
    return names


def _arrows(world):
    return [obj for obj in world.play.objects_of(ARROW, ("unit",)) if obj.alive()]


def _arrow_owner(world, arrow, names):
    if arrow.seated_transport is not None:
        guid, _ = arrow.seated_transport
        return guid if guid in names else None
    point = arrow.position()
    if point is None:
        return None
    candidates = []
    for guid in names:
        unit = _visible_player(world, guid)
        if unit is not None and _pinned(world, guid):
            ally_point = unit.position()
            if ally_point is not None and math.dist(ally_point, point) <= 2.0:
                candidates.append(guid)
    return candidates[0] if len(candidates) == 1 else None


def _kings(world):
    kings = []
    for entry, name in KINGS.items():
        king = world.play.nearest(entry, ("unit",), pred=lambda obj: obj.alive())
        if king is not None:
            point = king.position()
            kings.append({"guid": str(king.guid), "name": name, "health": king.health,
                          "distance": round(math.dist(world.pos, point), 2) if point is not None else None,
                          "activation_visual": ACTIVATION_VISUAL in _auras(world, king.guid),
                          "attackable": king.attackable(), "in_combat": bool(king.unit_flags & _IN_COMBAT)})
    return kings


def _active(king):
    return king["attackable"] and king["in_combat"]


def _unavailable(world):
    if world.map_id != MAP_ID:
        return "outside_instance"
    if world.pos is None or world.play.pending_worldport is not None:
        return "character_unavailable"
    return None


def _exit_state(world, state_field):
    # The passage opens only on DONE. The kings can stay attackable during cleanup.
    door = world.play.nearest(EXIT, ("go",))
    value = door.u32(state_field, None) if door is not None else None
    if value is None:
        return "unknown"
    return {0: "open", 1: "closed"}.get(value & 0xFF, "unknown")


def _wait(world, state_field, name, timeout):
    def done():
        if _unavailable(world) or _exit_state(world, state_field) == "open":
            return True
        return name is not None and any(king["name"] == name and _active(king) for king in _kings(world))

    world.play._wait(done, timeout, step=0.15)
    if reason := _unavailable(world):
        return {"status": reason}
    result = _status(world, state_field)
    if name is not None:
        result["requested"] = name
    if result["exit_state"] == "open":
        return dict(result, status="completed")
    if name in result["active"]:
        target = next(king for king in result["kings"] if king["name"] == name)
        return dict(result, status="active", target_guid=target["guid"])
    return dict(result, status="timed_out")


def _incoming(king):
    return king["activation_visual"] and not king["attackable"]


def _approach(world, timeout):
    candidates = [king for king in _kings(world) if _incoming(king)]
    if len(candidates) != 1:
        return {"status": "incoming_unavailable" if not candidates else "incoming_ambiguous"}
    king = candidates[0]
    guid = int(king["guid"])
    result = {"king": king["name"], "target_guid": king["guid"]}

    def destination():
        unit = world.play.objs.get(guid)
        if (_unavailable(world) or unit is None or not unit.alive() or unit.attackable()
                or ACTIVATION_VISUAL not in _auras(world, guid) or _pinned(world, world.char_guid)
                or world.play.is_dead() or world.play.vehicle):
            return None
        return unit.position()

    point = destination()
    if point is None:
        return dict(result, status="incoming_unavailable")
    movement = "held_position"
    if math.dist(world.pos, point) > _APPROACH_RANGE:
        movement = world.play.walk_to(destination, 2.0, "spirit-kings", ["approach"],
                                      timeout=timeout, abort_fn=lambda: destination() is None,
                                      fail="return", require_path=True, allow_ground_links=False)
    result["movement"] = movement
    if reason := _unavailable(world):
        return dict(result, status=reason)
    if _pinned(world, world.char_guid):
        return dict(result, status="character_pinned")
    point = destination()
    if point is None:
        return dict(result, status="incoming_unavailable")
    distance = math.dist(world.pos, point)
    return dict(result, distance=round(distance, 2),
                status="positioned" if distance <= _APPROACH_RANGE else "position_unconfirmed")


def _status(world, state_field):
    names = _party(world)
    members = []
    for guid, name in names.items():
        if _visible_player(world, guid) is not None:
            members.append({"guid": str(guid), "name": name, "pinned": _pinned(world, guid),
                            "maddening_shout": SHOUT in _auras(world, guid)})
    kings = _kings(world)
    arrows = []
    for arrow in _arrows(world):
        owner = _arrow_owner(world, arrow, names)
        point = arrow.position()
        arrows.append({"guid": str(arrow.guid), "ally_guid": str(owner) if owner is not None else None,
                       "health": arrow.health, "attackable": arrow.attackable(), "position": point,
                       "distance": round(math.dist(world.pos, point), 2) if point is not None else None})
    exit_state = _exit_state(world, state_field)
    candidates = [] if exit_state == "open" else kings
    return {"kings": kings, "members": members, "arrows": arrows, "exit_state": exit_state,
            "active": [king["name"] for king in candidates if _active(king)],
            "incoming": [king["name"] for king in candidates if _incoming(king)]}


def _free_target(world, names, guid):
    candidates = []
    for arrow in _arrows(world):
        if not arrow.attackable() or arrow.position() is None:
            continue
        owner = _arrow_owner(world, arrow, names)
        if (owner is not None and owner != world.char_guid and (guid is None or owner == guid)
                and _visible_player(world, owner) is not None and _pinned(world, owner)):
            candidates.append((arrow, owner))
    if guid is None and len({owner for _, owner in candidates}) > 1:
        return None, None, "ally_required"
    if not candidates:
        return None, None, "arrow_unavailable"
    arrow, owner = min(candidates, key=lambda item: (math.dist(world.pos, item[0].position()), item[0].guid))
    return arrow, owner, None


def _assist(world, action, spell, ally, timeout):
    names = _party(world)
    guid = None
    if ally is not None:
        guid = next((guid for guid, name in names.items() if ally == str(guid)
                     or name is not None and ally.casefold() == name.casefold()), None)
        if guid is None or guid == world.char_guid or _visible_player(world, guid) is None:
            return {"status": "ally_unavailable"}

    if action == "free":
        target, guid, error = _free_target(world, names, guid)
        if error:
            return {"status": error}
    else:
        target = _visible_player(world, guid)
        if SHOUT not in _auras(world, guid):
            return {"status": "shout_inactive", "ally_guid": str(guid)}
    result = {"target_guid": str(target.guid), "ally_guid": str(guid)}
    point = target.position()
    if point is None:
        return dict(result, status="target_position_unknown")

    def affected():
        return _pinned(world, guid) if action == "free" else SHOUT in _auras(world, guid)

    def target_available():
        return world.map_id == MAP_ID and _visible_player(world, guid) is not None

    deadline = time.monotonic() + timeout
    world.play.face(point)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return dict(result, status="timed_out")
    log = world.combat_log
    after = log.sequence
    cast = world.casts.run(world, spell, target.guid, min(8.0, remaining))
    result["cast"] = cast
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    world.play._wait(lambda: not target_available() or not affected(),
                     max(0.0, min(2.0, deadline - time.monotonic())), step=0.1)
    result["impact"] = next((row for row in reversed(log.events) if row["sequence"] > after
                             and row["type"] == "damage" and row.get("spell_id") == spell
                             and row["source_guid"] == str(world.char_guid)
                             and row["target_guid"] == str(target.guid)), None)
    if not target_available():
        return dict(result, status="ally_unavailable")
    if affected():
        return dict(result, status="still_pinned" if action == "free" else "shout_active")
    return dict(result, status="freed" if action == "free" else "shout_broken")


def execute(world, arguments, state_field):
    args = list(arguments)
    timeout = 20.0 if args and args[0] == "approach" else 10.0
    has_timeout = bool(args and args[-1].startswith("timeout="))
    if has_timeout:
        timeout = float(args.pop().partition("=")[2])
    if not args or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(_USAGE)
    action = args[0]
    if action in ("status", "approach", "wait-complete"):
        if len(args) != 1 or (action == "status" and has_timeout):
            raise ValueError(_USAGE)
    elif action == "wait-active":
        if len(args) != 2 or args[1] not in KINGS.values():
            raise ValueError(_USAGE)
    elif (action == "free" and len(args) in (2, 3)) or (action == "break-shout" and len(args) == 3):
        if not args[1].isascii() or not args[1].isdecimal() or not 0 < int(args[1]) < 1 << 32:
            raise ValueError(_USAGE)
        spell, ally = int(args[1]), args[2] if len(args) == 3 else None
    else:
        raise ValueError(_USAGE)

    if reason := _unavailable(world):
        result = {"status": reason}
    elif action == "status":
        result = dict(_status(world, state_field), status="inside")
    elif action in ("wait-active", "wait-complete"):
        result = _wait(world, state_field, args[1] if action == "wait-active" else None, timeout)
    elif action == "approach" and _exit_state(world, state_field) == "open":
        result = {"status": "completed", "exit_state": "open"}
    elif _pinned(world, world.char_guid):
        result = {"status": "character_pinned"}
    elif world.play.is_dead() or world.play.vehicle or world.play.flight.airborne or world.on_transport:
        result = {"status": "character_unavailable"}
    elif action == "approach":
        result = _approach(world, timeout)
    else:
        result = _assist(world, action, spell, ally, timeout)
    emit_data(world, "spirit_kings_result", dict(result, action=action, map_id=world.map_id))
