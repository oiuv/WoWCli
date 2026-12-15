"""Short, heading-relative moves over a checked stretch of ground."""

import math
from itertools import pairwise

from navpath import water
from wowcli.gameplay import flight_route, foot_path


USAGE = "usage: step left|right|back|forward YARDS [preview=1]"
ANGLES = {"forward": 0.0, "back": math.pi, "left": math.pi / 2, "right": -math.pi / 2}
MAX_YARDS = 20.0


def _arguments(args):
    preview = args[-1:] == ["preview=1"]
    parts = args[:-1] if preview else args
    if len(parts) != 2 or parts[0] not in ANGLES:
        raise ValueError(USAGE)
    try:
        distance = float(parts[1])
    except ValueError:
        raise ValueError(USAGE) from None
    if not 0 < distance <= MAX_YARDS:
        raise ValueError("step distance must be positive and at most 20 yards")
    return parts[0], distance, preview


def _clear(terrain, map_id, points, heading):
    """Check the corridor between mesh samples, including both shoulders."""
    data = terrain.default_data_dir()
    collision = flight_route.model_data(terrain)
    if not data or not collision:
        return "collision_unavailable"
    for x, y, z in points:
        column = water.column_at(data, map_id, x, y)
        if column and column[0] <= z < column[1]:
            return "in_water"
    offsets = [(-math.sin(heading) * side, math.cos(heading) * side, h)
               for side in (-.35, 0., .35) for h in (.3, 1.5)]
    for start, end in pairwise(points):
        for offset in offsets:
            a = tuple(v + d for v, d in zip(start, offset))
            b = tuple(v + d for v, d in zip(end, offset))
            if collision.first_hit(map_id, a, b):
                return "obstacle"
    return None


def _route(world, terrain, heading, length):
    origin = world.pos
    dx, dy = math.cos(heading), math.sin(heading)
    goal = (origin[0] + dx * length, origin[1] + dy * length, origin[2])
    if terrain is None:
        return "navigation_unavailable", None
    path, status = world.play.nav_path(origin, goal, step=.5, allow_partial=False)
    if not path or status != "ok":
        return ("navigation_unavailable" if status in ("nonav", "error") else "no_path"), None
    distances, points = foot_path.forward_track(origin, heading, path)
    if (len(points) < 2 or len(points) != len(path)
            or math.dist(points[-1][:2], goal[:2]) > .01):
        return "no_straight_path", None
    # Sample heights along the requested line. Keep the exact horizontal endpoint.
    distances[-1] = length
    if distances[-2] >= length:
        return "no_straight_path", None
    line = [(origin[0] + dx * d, origin[1] + dy * d, p[2]) for d, p in zip(distances, points)]
    try:
        reason = _clear(terrain, world.map_id, line, heading)
    except flight_route.COLLISION_ERRORS:
        return "collision_unavailable", None
    return reason, (distances, line)


def plan(world, terrain, direction, length):
    play, map_id, origin, facing = world.play, world.map_id, world.pos, world.orientation
    result = {"direction": direction, "yards": length, "map_id": map_id,
              "start": origin, "orientation": facing, "movement_sent": False}
    if reason := foot_path.blocked(world):
        return dict(result, status=reason), None
    speed = play.run_back_speed if direction == "back" else play.run_speed
    initial = speed()
    if initial <= 0:
        return dict(result, status="cannot_move"), None
    reason, route = _route(world, terrain, facing + ANGLES[direction], length)
    if reason:
        return dict(result, status=reason), None

    distances, points = route
    result.update(destination=points[-1], yards_per_second=initial, duration_ms=round(1000 * length / initial))
    return dict(result, status="ready"), (distances, points, speed)


def execute(world, args, terrain):
    direction, length, preview = _arguments(args)
    result, route = plan(world, terrain, direction, length)
    result["preview"] = preview
    if route is not None and not preview:
        distances, points, speed = route
        result.update(foot_path.follow(world, distances, points, direction, result["orientation"], speed))
    return result
