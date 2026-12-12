"""Observe arena Shadow Sight pickups and approach one on foot."""

import math
import time

from wowcli.session import emit_data


SPELL = 34709
PREPARATION = 32727
ENTRIES = (184663, 184664)
# The two arena objects are ordered by entry. Positive X is north, positive Y west.
POINTS = {
    559: ("south", "north"),  # Nagrand
    562: ("west", "east"),    # Blade's Edge
    572: ("north", "south"),  # Ruins of Lordaeron
    617: ("west", "east"),    # Dalaran Sewers
    618: ("south", "north"),  # Ring of Valor
    980: ("east", "west"),    # Tol'viron
    1134: ("east", "west"),   # Tiger's Peak
}
TRIGGER_RADIUS = 5.0
WAIT_TIMEOUT = 165.0  # 60s preparation plus up to 90s for the first spawn.
TAKE_TIMEOUT = 30.0
_USAGE = "usage: pvp-sight status | wait|take [POINT] [timeout=SECONDS]"


def _active(world, spell=SPELL):
    auras = world.play.combat.auras.get(world.char_guid, {})
    return any(row["spell_id"] == spell for _, row in auras.values())


def describe(world, countdown):
    visible = {obj.entry: obj for obj in world.play.objs.values() if obj.kind == "go" and obj.entry in ENTRIES}
    points = []
    for entry, name in zip(ENTRIES, POINTS[world.map_id]):
        obj = visible.get(entry)
        position = obj.position() if obj else None
        distance = math.dist(world.pos, position) if world.pos is not None and position is not None else None
        points.append({"point": name, "entry": entry, "visible": obj is not None,
                       "guid": str(obj.guid) if obj else None, "position": position,
                       "distance": round(distance, 2) if distance is not None else None})
    # Some realms expose the objects while the starting gates are closed.
    preparing = countdown is not None or _active(world, PREPARATION)
    return {"spell_id": SPELL, "active": _active(world), "preparing": preparing, "points": points}


def _select(view, name):
    if view["preparing"]:
        return None
    candidates = (point for point in view["points"]
                  if point["distance"] is not None and (name is None or point["point"] == name))
    return min(candidates, key=lambda point: point["distance"], default=None)


def _pickup(world, action, name, timeout):
    play = world.play
    arena = world.map_id
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def blocked():
        if world.map_id != arena or play.pending_worldport is not None:
            return "arena_left"
        if world.pvp_match.scoreboard and world.pvp_match.scoreboard["finished"]:
            return "match_finished"
        if (world.pos is None or play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport):
            return "character_unavailable"
        return None

    def view():
        return world.pvp_match.snapshot(world)["shadow_sight"]

    if action == "wait":
        play._wait(lambda: blocked() or _select(view(), name) is not None, remaining(), step=0.2)
    if error := blocked():
        return {"status": error}
    observed = view()
    if action == "take" and observed["preparing"]:
        return {"status": "preparing"}
    if action == "take" and observed["active"]:
        return {"status": "already_active"}
    target = _select(observed, name)
    if target is None:
        return {"status": "timed_out" if action == "wait" else "not_visible"}
    if action == "wait":
        return dict(target, status="visible")

    guid = int(target["guid"])
    result = {"point": target["point"], "guid": target["guid"], "entry": target["entry"]}

    def position():
        obj = play.objs.get(guid)
        return obj.position() if obj is not None and obj.kind == "go" and obj.entry == target["entry"] else None

    def stop():
        return blocked() or _active(world) or position() is None

    # These objects are proximity triggers. Only the personal aura confirms a pickup.
    movement = play.walk_to(position, 1.1, "pvp-sight", ["take", target["point"]], timeout=remaining(),
                            abort_fn=stop, fail="return", require_path=True, allow_ground_links=False)
    if error := blocked():
        return dict(result, status=error)
    if not _active(world) and (movement == "ok" or position() is None):
        play._wait(lambda: blocked() or _active(world), min(3.0, remaining()), step=0.1)
    if error := blocked():
        return dict(result, status=error)
    if _active(world):
        # Both triggers grant the same aura. Check which one the walk reached.
        distance = math.dist(world.pos, target["position"])
        status = "acquired" if distance <= TRIGGER_RADIUS else "point_unconfirmed"
        return dict(result, status=status, spell_id=SPELL, active=True, distance=round(distance, 2))
    result["movement"] = movement
    if not remaining():
        return dict(result, status="timed_out")
    if position() is None:
        return dict(result, status="pickup_gone")
    return dict(result, status="pickup_unconfirmed" if movement == "ok" else "unreachable")


def execute(world, arguments):
    args = list(arguments)
    if not args:
        raise ValueError(_USAGE)
    action = args.pop(0)
    timeout = WAIT_TIMEOUT if action == "wait" else TAKE_TIMEOUT
    if args and action in ("take", "wait") and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
    if action == "status":
        if args:
            raise ValueError(_USAGE)
    elif action not in ("take", "wait") or len(args) > 1 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(_USAGE)

    map_id = world.map_id
    name = args[0] if args else None
    if map_id not in POINTS:
        result = {"status": "outside_arena"}
    elif action == "status":
        snapshot = world.pvp_match.snapshot(world)
        result = dict(snapshot["shadow_sight"], status=snapshot["status"])
    elif name is not None and name not in POINTS[map_id]:
        raise ValueError("choose a Shadow Sight point from " + ", ".join(POINTS[map_id]))
    else:
        result = _pickup(world, action, name, timeout)
    emit_data(world, "pvp_sight_result", dict(result, action=action, map_id=map_id))
