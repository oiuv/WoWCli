"""Observe Raigonn and follow the native artillery handoff to the weak spot."""

import math
import time

from wowcli.gameplay import vehicles
from wowcli.session import emit_data


MAP_ID = 962
RAIGONN, WEAK_SPOT, ARTILLERY = 56877, 56895, 59819
_IMPERVIOUS = 107118
_BROKEN_CARAPACE = {111742, 107146}
_SPELLCLICK = 0x01000000
_NOT_SELECTABLE = 0x02000000
_BOARD_RANGE = 3.5
_USAGE = "usage: raigonn status | board [GUID] [timeout=SECONDS]"


def _clickable(unit):
    return unit.alive() and bool(unit.npc_flags & _SPELLCLICK) and not unit.unit_flags & _NOT_SELECTABLE


def _describe(world, unit):
    if unit is None:
        return None
    return {"guid": str(unit.guid), "entry": unit.entry, "position": unit.position(),
            "distance": round(math.dist(world.pos, unit.position()), 2),
            "health": unit.health, "max_health": unit.max_health, "alive": unit.alive()}


def _active_weak_spot(world, visible):
    visible_guid = str(visible.guid) if visible is not None else None
    return next((guid for guid, frame in world.instance_encounters.active.items()
                 if frame.get("unit_entry") == WEAK_SPOT or guid == visible_guid), None)


def _phase(world, boss, active_weak_spot):
    if boss is None:
        return "unobserved"
    if not boss.alive():
        return "defeated"
    auras = {row["spell_id"] for _, row in world.play.combat.auras.get(boss.guid, {}).values()}
    if _BROKEN_CARAPACE & auras:
        return "exposed"
    if active_weak_spot is not None:
        return "weak_spot"
    return "armored" if _IMPERVIOUS in auras else "unobserved"


def _artillery(world):
    return sorted(world.play.objects_of(ARTILLERY, ("unit",)),
                  key=lambda unit: (math.dist(world.pos, unit.position()), unit.guid))


def _status(world):
    boss = world.play.nearest(RAIGONN, ("unit",))
    weak_spot = world.play.nearest(WEAK_SPOT, ("unit",))
    active_weak_spot = _active_weak_spot(world, weak_spot)
    return {"status": "inside", "phase": _phase(world, boss, active_weak_spot), "boss": _describe(world, boss),
            "active_weak_spot_guid": active_weak_spot, "weak_spot": _describe(world, weak_spot),
            "artillery": [dict(_describe(world, unit), clickable=_clickable(unit)) for unit in _artillery(world)],
            "vehicle": vehicles.snapshot(world)}


def _unavailable(world):
    return (world.map_id != MAP_ID or world.pos is None or world.play.pending_worldport is not None
            or world.play.is_dead())


def _board(world, requested, remaining):
    play = world.play
    vehicle = vehicles.snapshot(world)
    if vehicle["entry"] == WEAK_SPOT and vehicle["seat"] is not None:
        return {"status": "already_seated", "vehicle": vehicle}
    if play.vehicle or world.on_transport:
        return {"status": "character_unavailable", "vehicle": vehicle}

    candidates = [unit for unit in _artillery(world) if requested is None or requested == unit.guid]
    launcher = next((unit for unit in candidates if _clickable(unit)), None)
    if launcher is None:
        return {"status": "artillery_locked" if candidates else "artillery_unavailable"}
    guid = launcher.guid

    def destination():
        unit = play.objs.get(guid)
        return unit.position() if unit is not None and _clickable(unit) else None

    if math.dist(world.pos, launcher.position()) > _BOARD_RANGE:
        reached = play.walk_to(destination, _BOARD_RANGE, "raigonn", ["board", str(guid)], timeout=remaining(),
                               abort_fn=lambda: _unavailable(world), fail="return", require_path=True)
        if _unavailable(world):
            return {"status": "character_unavailable"}
        if reached != "ok":
            return {"status": "artillery_unreachable" if remaining() else "timed_out"}
    point = destination()
    if point is None or math.dist(world.pos, point) > _BOARD_RANGE + 0.5:
        return {"status": "artillery_unavailable"}
    if not remaining():
        return {"status": "timed_out"}

    boarded_launcher = False

    def reached_weak_spot():
        nonlocal boarded_launcher
        if not play.vehicle or play.vehicle_seat is None:
            return False
        if play.vehicle_guid == guid:
            boarded_launcher = True
        base = play.objs.get(play.vehicle_guid)
        return base is not None and base.entry == WEAK_SPOT

    play.face(point)
    world.spellclick(guid)
    play._wait(lambda: _unavailable(world) or reached_weak_spot(), min(8, remaining()))
    if reached_weak_spot():
        status = "seated_on_weak_spot"
    elif _unavailable(world):
        status = "character_unavailable"
    else:
        status = "transfer_unconfirmed" if boarded_launcher else "boarding_unconfirmed"
    return {"status": status, "artillery_guid": str(guid), "vehicle": vehicles.snapshot(world)}


def execute(world, args):
    if not args:
        raise ValueError(_USAGE)
    action, *options = args
    timeout = float(options.pop().partition("=")[2]) if options and options[-1].startswith("timeout=") else 30.0
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    if (action not in ("status", "board") or (action == "status" and len(args) != 1)
            or len(options) > 1 or (options and not (options[0].isascii() and options[0].isdecimal()))):
        raise ValueError(_USAGE)
    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif action == "status" and world.pos is not None and world.play.pending_worldport is None:
        result = _status(world)
    elif _unavailable(world):
        result = {"status": "character_unavailable"}
    else:
        deadline = time.monotonic() + timeout
        result = _board(world, int(options[0]) if options else None, lambda: max(0.0, deadline - time.monotonic()))
    emit_data(world, "raigonn_result", dict(result, action=action, map_id=world.map_id))
