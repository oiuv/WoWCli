"""Return from the Heart of Acherus to the roof on the Eastern Kingdoms map."""

import math

from wowcli.gameplay import flight_route


# All four return triggers on map 0 have this destination. Their entry
# volumes are sealed in the WMO. The balcony has both a floor and open sky.
ROOF = (2462.76, -5598.19, 550.22)
BALCONY = (2396.04, -5644.04, 421.45)


def applies(world, destination, airborne):
    point = world.pos
    return (not airborne and world.map_id == 0 and point is not None
            and math.dist(destination, ROOF[:2]) <= 1.0
            and abs(point[2] - BALCONY[2]) <= 4.0
            and math.dist(point[:2], ROOF[:2]) <= 105.0
            and math.dist(point, BALCONY) > 1.0)


def preview(world, destination, terrain, collision):
    """Require a full ground path and a clear ascent before leaving a wing."""
    if terrain is None:
        return {"status": "terrain_unavailable"}
    if collision is None:
        return {"status": "collision_data_unavailable"}
    path, status = world.play.nav_path(world.pos, BALCONY, allow_partial=False)
    if (not path or status != "ok" or math.dist(path[0], world.pos) > 4
            or math.dist(path[-1], BALCONY) > 0.75):
        return {"status": "launch_unreachable"}
    try:
        plan = flight_route.plan_flight(terrain, 0, path[-1], destination, collision)
    except (OSError, RuntimeError, ValueError):
        return {"status": "terrain_unavailable"}
    if plan["status"] == "planned":
        if math.dist(plan["waypoints"][-1], ROOF) > 2:
            return {"status": "landing_unavailable"}
        plan.update(ground_start=world.pos, ground_takeoff=path[-1],
                    ground_distance=sum(math.dist(a, b) for a, b in zip(path, path[1:])))
    return plan


def approach(world, flight, point, remaining):
    if not remaining():
        return "timed_out"
    result = world.play.walk_to(lambda: point, 0.25, "fly-travel", [], timeout=remaining(),
                                abort_fn=lambda: not remaining() or not flight.available(world),
                                pathfinder=lambda a, b: world.play.nav_path(a, b, allow_partial=False),
                                fail="return", require_path=True, allow_ground_links=False,
                                stop_on_transfer=True)
    if result == "transfer" or world.map_id != 0 or world.play.pending_worldport is not None:
        return "unexpected_arrival"
    if not remaining():
        return "timed_out"
    if result != "ok" or math.dist(world.pos, point) > 0.75:
        return "launch_unreachable"
    if not flight.available(world):
        return "character_unavailable"
    return None
