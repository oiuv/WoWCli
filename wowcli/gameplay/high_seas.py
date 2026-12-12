"""Movement on and between the ships in Battle on the High Seas."""

import math
import time

from wowcli.gameplay.vehicles import BOARDING_RANGE
from wowcli.gameplay.world_view import interaction_blocks
from wowcli.session import emit_data


MAP = 1099
DEFAULT_TIMEOUT = 20.
NETS = (216076, 216077, 216078)
SPELLCLICK = 0x01000000
NOT_SELECTABLE = 0x02000000
# Player transfers from transportCannonsPos in battle_on_the_high_seas.h.
TRANSFERS = {71331: (2334.34, -4210.11, 11.17)}


def path(terrain, start, goal, step, lift):
    """Only a complete path on the deck is walkable, including for ghosts."""
    blocked = None, "deck_unreachable"
    if terrain is None:
        return blocked
    try:
        points = terrain.find_path(MAP, tuple(start), tuple(goal), step=step, allow_partial=False)
    except (RuntimeError, OSError, ValueError):
        return blocked
    if not points or math.dist(start, points[0]) > 2.:
        return blocked
    lifted = [(x, y, z + lift) for x, y, z in points]
    # walk_to may append a straight segment if the mesh ended short.
    if math.dist(lifted[-1], goal) > 2.:
        return blocked
    return lifted, "ok"


def _landing(entry, x):
    # netScalePos in battle_on_the_high_seas.h. The two rope ladders share an entry.
    if entry == 216076:
        return (2444.25, -4082.86, 8.78)
    if entry == 216078:
        return (2312.62, -4221.86, 11.28)
    return (2165.21, -4201.07, 21.80) if x < 2200 else (2343.30, -4103.92, 21.85)


def _nets(world, entry):
    rows = []
    for key in NETS if entry is None else (entry,):
        for obj in world.play.objects_of(key, ("go",)):
            point = obj.position()
            distance = math.dist(world.pos, point)
            rows.append({
                "guid": str(obj.guid), "entry": key, "position": point,
                "landing": _landing(key, point[0]), "distance_yards": round(distance, 2),
                "in_range": distance <= 5., "blocks": interaction_blocks(obj.go_flags),
            })
    return sorted(rows, key=lambda row: row["distance_yards"])


def _unavailable(world):
    play = world.play
    if world.map_id != MAP:
        return "outside_scenario"
    if world.pos is None or play.pending_worldport is not None or not play.me() or play.is_dead():
        return "character_unavailable"
    return None


def _busy(world):
    play = world.play
    return (play.vehicle or play.on_taxi() or world.on_transport or play.flight.airborne
            or play.rooted or play.own_spline is not None or world._mguid() != world.char_guid)


def _ride(world, action, target, vehicle, deadline):
    play = world.play

    def seated():
        unit = play.objs.get(play.vehicle_guid)
        return (play.vehicle and play.vehicle_seat is not None and unit and unit.entry == vehicle
                and (action != "cross" or str(play.vehicle_guid) == target["guid"]))

    def arrived():
        return (not play.vehicle and play.own_spline is None and world._mguid() == world.char_guid
                and math.dist(world.pos, target["landing"]) <= 2.)

    def wait_for(condition, failure):
        remaining = max(0., deadline - time.monotonic())
        seen = play._wait(lambda: _unavailable(world) or condition(), remaining, step=.1)
        return _unavailable(world) or (None if seen else failure)

    error = wait_for(seated, "boarding_unconfirmed")
    if error:
        return error
    emit_data(world, "high_seas_progress", {
        "action": action, "status": "boarded", "guid": target["guid"],
        "vehicle_guid": str(play.vehicle_guid), "vehicle_entry": vehicle, "seat": play.vehicle_seat,
    })
    return wait_for(arrived, "landing_unconfirmed") or "arrived"


def _routes(world, entry):
    rows = []
    for key in TRANSFERS if entry is None else (entry,):
        for obj in world.play.objects_of(key, ("unit",)):
            point = obj.position()
            rows.append({
                "guid": str(obj.guid), "entry": key, "position": point,
                "landing": TRANSFERS[key], "distance_yards": round(math.dist(world.pos, point), 2),
                "available": _selectable(obj),
            })
    return sorted(rows, key=lambda row: row["distance_yards"])


def _selectable(obj):
    return obj.alive() and bool(obj.npc_flags & SPELLCLICK) and not obj.unit_flags & NOT_SELECTABLE


def _cross(world, entry, deadline, result):
    routes = _routes(world, entry)
    if not routes:
        return "transfer_unavailable"
    target = result["target"] = routes[0]
    if not target["available"]:
        return "interaction_blocked"
    guid = int(target["guid"])
    play = world.play

    def destination():
        obj = play.objs.get(guid)
        if obj and obj.entry == target["entry"] and _selectable(obj):
            return obj.position()
        return None

    def blocked():
        return _unavailable(world) or _busy(world)

    if math.dist(world.pos, target["position"]) > BOARDING_RANGE:
        outcome = play.walk_to(destination, BOARDING_RANGE, "high-seas", ["cross"],
                               timeout=max(0., deadline - time.monotonic()), fail="return",
                               require_path=True, abort_fn=blocked)
        if blocked():
            return _unavailable(world) or "movement_unavailable"
        if outcome != "ok":
            return "timed_out" if time.monotonic() >= deadline else "approach_failed"
    point = destination()
    if not point:
        return "transfer_unavailable"
    if math.dist(world.pos, point) > BOARDING_RANGE + .5:
        return "out_of_range"
    if time.monotonic() >= deadline:
        return "timed_out"
    play.face(point)
    world.spellclick(guid)
    return _ride(world, "cross", target, target["entry"], deadline)


def _parse(args):
    if args == ["status"]:
        return "status", None, DEFAULT_TIMEOUT
    parts = list(args)
    timeout = DEFAULT_TIMEOUT
    if parts and parts[-1].startswith("timeout="):
        timeout = float(parts.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
    if not (1 <= len(parts) <= 2 and parts[0] in ("climb", "cross")
            and (len(parts) == 1 or parts[1].isdecimal())):
        raise ValueError("usage: high-seas status | climb [ENTRY] | cross [ENTRY] [timeout=SECONDS]")
    entry = int(parts[1]) if len(parts) == 2 else None
    valid = NETS if parts[0] == "climb" else TRANSFERS
    if entry is not None and entry not in valid:
        raise ValueError(f"expected a {parts[0]} entry from: {', '.join(map(str, valid))}")
    return parts[0], entry, timeout


def _climb(world, entry, deadline, result):
    nets = _nets(world, entry)
    if not nets:
        return "net_unavailable"
    net = result["target"] = nets[0]
    if net["blocks"]:
        return "interaction_blocked"
    if not net["in_range"]:
        return "out_of_range"
    world.gameobject_use(int(net["guid"]))
    return _ride(world, "climb", net, 67331, deadline)


def execute(world, args):
    action, entry, timeout = _parse(args)
    status = _unavailable(world)
    result = {"action": action}
    if not status:
        if action == "status":
            result.update(nets=_nets(world, None), transfers=_routes(world, None))
            status = "observed"
        elif _busy(world):
            status = "movement_unavailable"
        else:
            take = _climb if action == "climb" else _cross
            status = take(world, entry, time.monotonic() + timeout, result)
    emit_data(world, "high_seas_result", dict(result, status=status, map_id=world.map_id, position=world.pos))
