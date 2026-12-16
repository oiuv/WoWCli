"""Walk a fixed target until arrival or a server transfer replaces the move."""

import math
import time

from navpath import nav
from wowcli.gameplay import mounts, movement_speed


SWIMMING = 0x100000
FLYING = 0x1000000 | 0x800000  # FLYING | CAN_FLY for a controlled vehicle


def within_range(position, goal, radius):
    # DBC and mesh elevations can differ by a few yards on the same floor.
    return (math.dist(position[:3], goal[:3]) <= radius or
            (math.dist(position[:2], goal[:2]) <= radius and abs(position[2] - goal[2]) <= 4.0))


def checked_route(play, start, goal, radius, info):
    points, status = play.nav_path(start, goal)
    info.clear()
    if not points:
        info["reason"] = {"nonav": "navigation_unavailable", "error": "navigation_error",
                          "nopath": "no_mesh_path"}.get(status, status)
        return None, "navigation_timeout" if status == "navigation_timeout" else "no_path"
    end = points[-1]
    info.update(path_end=end, gap=math.dist(end, goal), partial=status == "partial",
                path_length=sum(math.dist(a, b) for a, b in zip(points, points[1:])))
    if not within_range(points[0], start, 4.0):
        info["reason"] = "start_off_mesh"
    elif not within_range(end, goal, radius):
        info["reason"] = "partial_path" if info["partial"] else "end_out_of_range"
    else:
        return points, status
    return None, "no_path"


def validate_walk(world, options):
    mode = options.get("walk", "0")
    if mode not in ("0", "1"):
        raise ValueError("expected walk=0 or walk=1")
    if mode == "1":
        play, me = world.play, world.play.me()
        if (any(options.get(key, "0") not in ("", "0") for key in ("swim", "fly"))
                or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()
                or world._mguid() != world.char_guid or (me and me.unit_flags & mounts.UNIT_FLAG_MOUNT)):
            raise ValueError("walk=1 requires an ordinary ground route on foot")


def execute(world, args, positionals, options, timeout, stuck_s):
    if len(positionals) != 1:
        raise ValueError("usage: goto-path X,Y,Z [map=ID] [range=R] [preview=1] [timeout=S] [stuck=S] [walk=1|swim=1]")
    goal = tuple(float(v) for v in positionals[0].split(","))
    if len(goal) != 3 or not all(map(math.isfinite, goal)):
        raise ValueError("goto-path requires three finite coordinates X,Y,Z")
    return walk(world, goal, args, options, timeout, stuck_s, verb="goto-path")


def walk(world, goal, args, options, timeout, stuck_s, *, verb):
    radius = float(options.get("range", 1.5))
    if not math.isfinite(radius) or radius < 0:
        raise ValueError("range must be finite and nonnegative")
    if not all(math.isfinite(t) and t > 0 for t in (timeout, stuck_s)):
        raise ValueError("timeout and stuck must be finite and positive")

    play = world.play
    origin = world.map_id
    if "map" in options and origin != int(options["map"]):
        play.stuck(verb, args, "wrong-map have=%s want=%s" % (origin, options["map"]))
    flags = SWIMMING if options.get("swim", "0") not in ("0", "") else 0
    if options.get("fly", "0") not in ("0", ""):
        flags |= FLYING
    preview = options.get("preview", "0") == "1"
    if play.on_taxi():
        return {"status": "on_taxi", "preview": preview, "map_id": origin, "position": world.pos, "destination": goal}
    if preview and (flags or play.vehicle):
        raise ValueError("preview requires an ordinary ground destination")
    walking = options.get("walk") == "1"
    pace = {"mode": "walk", "yards_per_second": play.walk_speed()} if walking else {}
    info = {}
    deadline = time.monotonic() + timeout

    def checked(start, end):
        return checked_route(play, start, end, radius, info)

    if preview:
        result = {"preview": True, "map_id": origin, "position": world.pos, "destination": goal, **pace}
        if within_range(world.pos, goal, radius):
            return dict(result, status="in_range")
        with nav.limit_deadline(deadline):
            points, status = checked(world.pos, goal)
        return dict(result, status="route_available" if points else status, **info)

    # Only send ground steps backed by the navigation mesh or a verified link.
    # A partial path is sufficient if its last point meets the requested range.
    ground = not flags and not play.vehicle
    previous = play.extra_move_flags
    play.extra_move_flags = movement_speed.WALKING if walking else flags
    try:
        with nav.limit_deadline(deadline):
            outcome = play.walk_to(lambda: goal, radius, verb, args, timeout=timeout,
                                   stuck_s=stuck_s, stop_on_transfer=True, require_path=ground,
                                   pathfinder=checked if ground else None)
    finally:
        play.extra_move_flags = previous

    result = {"from_map_id": origin, "destination": goal, "map_id": world.map_id, "position": world.pos, **pace}
    if outcome == "ok":
        play.ok(verb, args, "pos=%s" % play.pos_str())
        result["status"] = "arrived"
    elif outcome in ("no_path", "navigation_timeout"):
        result.update(status=outcome, **info)
    elif outcome == "transfer" and play.pending_worldport is not None:
        result.update(status="transfer_pending", target_map_id=play.pending_worldport)
    elif outcome == "transfer":
        result.update(status="teleported", arrival=play.teleport_arrival)
    else:
        result["status"] = "interrupted"
    return result
