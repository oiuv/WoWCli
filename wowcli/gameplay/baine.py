"""Pick up and return the Echo of Baine's totems in End Time."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 938
BAINE, TOTEM = 54431, 54434
CARRYING, THROW, IMPACT = 107837, 101603, 101602
SPELLCLICK = 0x01000000
NOT_SELECTABLE = 0x02000000
PICKUP_RANGE = 3.3
_USAGE = "usage: baine status | pickup [GUID] | throw, with optional timeout=SECONDS"


def _carrying(world):
    return any(row["spell_id"] == CARRYING
               for _, row in world.play.combat.auras.get(world.char_guid, {}).values())


def _boss(world):
    return world.play.nearest(BAINE, ("unit",), pred=lambda obj: obj.position() is not None)


def _totems(world):
    return sorted((obj for obj in world.play.objects_of(TOTEM, ("unit",))
                   if obj.alive() and obj.position() is not None),
                  key=lambda obj: (math.dist(world.pos, obj.position()), obj.guid))


def _clickable(obj):
    return bool(obj.npc_flags & SPELLCLICK) and not obj.unit_flags & NOT_SELECTABLE


def _unavailable(world):
    play = world.play
    return (world.map_id != MAP_ID or world.pos is None or play.pending_worldport is not None or play.is_dead()
            or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi())


def _status(world):
    boss = _boss(world)
    return {"boss": {"guid": str(boss.guid), "position": boss.position(), "health": boss.health,
                     "max_health": boss.max_health} if boss else None,
            "carrying": _carrying(world),
            "totems": [{"guid": str(obj.guid), "position": obj.position(), "clickable": _clickable(obj),
                        "distance": round(math.dist(world.pos, obj.position()), 2)} for obj in _totems(world)]}


def _pickup(world, target, remaining):
    play = world.play
    if _carrying(world):
        return {"status": "already_carrying"}

    def candidate():
        return next((obj for obj in _totems(world) if _clickable(obj)
                     and (target is None or obj.guid == target)), None)

    if target is None and candidate() is None:
        play._wait(lambda: _unavailable(world) or candidate() is not None, remaining(), step=0.15)
    if _unavailable(world):
        return {"status": "character_unavailable"}
    totem = candidate()
    if totem is None:
        return {"status": "totem_unavailable"}
    guid = totem.guid
    result = {"totem_guid": str(guid)}

    def position():
        obj = play.objs.get(guid)
        return obj.position() if obj is not None and obj.alive() and _clickable(obj) else None

    if math.dist(world.pos, totem.position()) > PICKUP_RANGE:
        play.walk_to(position, PICKUP_RANGE, "baine", ["pickup", str(guid)], fail="return", timeout=remaining(),
                     abort_fn=lambda: _unavailable(world) or position() is None, require_path=True)
    if _unavailable(world):
        return dict(result, status="character_unavailable")
    point = position()
    if point is None:
        return dict(result, status="totem_unavailable")
    if math.dist(world.pos, point) > PICKUP_RANGE + 0.5:
        return dict(result, status="totem_unreachable")
    if not remaining():
        return dict(result, status="timed_out")
    world.spellclick(guid)
    play._wait(lambda: _unavailable(world) or _carrying(world), min(2.0, remaining()), step=0.1)
    return dict(result, status="picked_up" if _carrying(world) else "pickup_unconfirmed")


def _throw(world, remaining):
    if not _carrying(world):
        return {"status": "no_totem"}
    boss = _boss(world)
    if boss is None or not boss.alive():
        return {"status": "boss_unavailable"}

    combat = world.combat_log
    after = combat.sequence
    source_guid, target_guid = str(world.char_guid), str(boss.guid)
    destination = boss.position()
    result = {"boss_guid": target_guid, "destination": destination}
    cast = world.casts.run(world, THROW, None, min(5.0, remaining()), destination=destination)
    result["cast"] = cast
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def hit():
        return next((row for row in reversed(combat.events) if row["sequence"] > after
                     and row["type"] == "damage" and row.get("spell_id") == IMPACT
                     and row["source_guid"] == source_guid and row["target_guid"] == target_guid), None)

    world.play._wait(lambda: _unavailable(world) or (hit() is not None and not _carrying(world)),
                     min(3.0, remaining()), step=0.1)
    impact = hit()
    return dict(result, status="hit" if impact else "impact_unconfirmed", impact=impact)


def execute(world, args):
    arguments = list(args)
    timeout = 18.0
    if arguments and arguments[-1].startswith("timeout="):
        timeout = float(arguments.pop().partition("=")[2])
    if (not arguments or len(arguments) > 2 or arguments[0] not in ("status", "pickup", "throw")
            or (len(arguments) == 2 and arguments[0] != "pickup") or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(_USAGE)
    action = arguments[0]
    target = None
    if len(arguments) == 2:
        guid = arguments[1]
        if not guid.isdecimal() or not 0 < int(guid) < 1 << 64:
            raise ValueError(_USAGE)
        target = int(guid)

    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    elif action == "status":
        result = dict(_status(world), status="inside")
    elif _unavailable(world):
        result = {"status": "character_unavailable"}
    else:
        deadline = time.monotonic() + timeout

        def remaining():
            return max(0.0, deadline - time.monotonic())

        outcome = _pickup(world, target, remaining) if action == "pickup" else _throw(world, remaining)
        result = dict(_status(world), **outcome) if world.map_id == MAP_ID and world.pos is not None else outcome
    emit_data(world, "baine_result", dict(result, action=action, map_id=world.map_id))
