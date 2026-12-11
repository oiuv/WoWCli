"""Observe and rescue party members during the Spirit Kings encounter."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 1008
KINGS = {60709: "qiang", 60710: "subetai", 60708: "meng", 60701: "zian"}
ARROW = 60958
PINNED, PINNED_DAMAGE, SHOUT = 118145, 118135, 117708
_IN_COMBAT = 0x00080000
_USAGE = "usage: spirit-kings status | free SPELL_ID [ALLY] | break-shout SPELL_ID ALLY [timeout=SECONDS]"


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


def _status(world):
    names = _party(world)
    members = []
    for guid, name in names.items():
        if _visible_player(world, guid) is not None:
            members.append({"guid": str(guid), "name": name, "pinned": _pinned(world, guid),
                            "maddening_shout": SHOUT in _auras(world, guid)})
    kings = []
    for entry, name in KINGS.items():
        king = world.play.nearest(entry, ("unit",), pred=lambda obj: obj.alive())
        if king is not None:
            kings.append({"guid": str(king.guid), "name": name, "health": king.health,
                          "attackable": king.attackable(), "in_combat": bool(king.unit_flags & _IN_COMBAT)})
    arrows = []
    for arrow in _arrows(world):
        owner = _arrow_owner(world, arrow, names)
        point = arrow.position()
        arrows.append({"guid": str(arrow.guid), "ally_guid": str(owner) if owner is not None else None,
                       "health": arrow.health, "attackable": arrow.attackable(), "position": point,
                       "distance": round(math.dist(world.pos, point), 2) if point is not None else None})
    return {"kings": kings, "members": members, "arrows": arrows}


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


def execute(world, arguments):
    args = list(arguments)
    timeout = 10.0
    has_timeout = bool(args and args[-1].startswith("timeout="))
    if has_timeout:
        timeout = float(args.pop().partition("=")[2])
    if not args or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(_USAGE)
    action = args[0]
    if action == "status" and len(args) == 1 and not has_timeout:
        spell, ally = None, None
    elif (action == "free" and len(args) in (2, 3)) or (action == "break-shout" and len(args) == 3):
        if not args[1].isascii() or not args[1].isdecimal() or not 0 < int(args[1]) < 1 << 32:
            raise ValueError(_USAGE)
        spell, ally = int(args[1]), args[2] if len(args) == 3 else None
    else:
        raise ValueError(_USAGE)

    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    elif action == "status":
        result = dict(_status(world), status="inside")
    elif _pinned(world, world.char_guid):
        result = {"status": "character_pinned"}
    elif world.play.is_dead() or world.play.vehicle or world.play.flight.airborne or world.on_transport:
        result = {"status": "character_unavailable"}
    else:
        result = _assist(world, action, spell, ally, timeout)
    emit_data(world, "spirit_kings_result", dict(result, action=action, map_id=world.map_id))
