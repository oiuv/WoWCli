"""Find a walkable departure when a ceiling prevents a vertical takeoff."""

import math
from itertools import pairwise

from wowcli.gameplay import flight_route


RADII = (12., 24., 36., 48., 72.)
BEARINGS = tuple(math.tau * i / 16 for i in range(16))


def nearby(world, direct, plan_at, remaining):
    """Rank candidate launch sites by actual walk length, including detours to doors."""
    start = world.pos
    if direct["status"] == "model_clearance":
        hit = direct.get("obstacle", {}).get("position")
        if not hit or math.dist(start[:2], hit[:2]) > 1.0:
            return direct
    elif direct["status"] != "takeoff_surface_unavailable":
        return direct

    candidates = {}
    for radius, next_radius in pairwise((*RADII, math.inf)):
        for angle in BEARINGS:
            if remaining is not None and not remaining():
                return {"status": "timed_out"}
            x, y = start[0] + radius * math.cos(angle), start[1] + radius * math.sin(angle)
            if max(abs(x), abs(y)) > flight_route.MAP_COORD_LIMIT:
                continue
            path, status = world.play.nav_path(start, (x, y, start[2]), allow_partial=False)
            if (status != "ok" or not path or math.dist(start, path[0]) > 4.0
                    or math.dist((x, y), path[-1][:2]) > 2.0):
                continue
            length = sum(math.dist(a, b) for a, b in pairwise(path))
            candidates[tuple(path[-1])] = length

        # A later ring cannot beat a walk shorter than its radius minus
        # the four-yard start and two-yard endpoint tolerances.
        for point, distance in sorted(candidates.items(), key=lambda row: row[1]):
            if distance > next_radius - 6.:
                break
            del candidates[point]
            if remaining is not None and not remaining():
                return {"status": "timed_out"}
            plan = plan_at(point)
            if plan["status"] == "planned":
                return dict(plan, ground_start=start, ground_takeoff=point, ground_distance=distance)
    return direct


def approach(world, flight, plan, remaining):
    map_id, point = world.map_id, plan["ground_takeoff"]
    speed = world.play.ground_speed()
    if not remaining():
        return "timed_out"
    if speed <= 0 or not flight.available(world):
        return "character_unavailable"
    if plan["ground_distance"] / speed > remaining():
        return "insufficient_time"
    result = world.play.walk_to(lambda: point, 0.25, "fly-travel", [], timeout=remaining(),
                                abort_fn=lambda: not remaining() or not flight.available(world),
                                pathfinder=lambda a, b: world.play.nav_path(a, b, allow_partial=False),
                                fail="return", require_path=True, allow_ground_links=False,
                                stop_on_transfer=True)
    if result == "transfer" or world.map_id != map_id or world.play.pending_worldport is not None:
        return "unexpected_arrival"
    if not remaining():
        return "timed_out"
    if not flight.available(world):
        return "character_unavailable"
    if result != "ok" or math.dist(world.pos, point) > 0.75:
        return "launch_unreachable"
    return None
