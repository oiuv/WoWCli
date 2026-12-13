"""Cross a checked outdoor water surface on foot with a realm-granted effect."""

import math

from navpath import water
from wowcli.gameplay import flight_route, foot_path, movement_effects


USAGE = "usage: water-walk X,Y [preview=1] [timeout=SECONDS]"


def _parse(args):
    if not args:
        raise ValueError(USAGE)
    try:
        x, y = map(float, args[0].split(","))
        options = dict(token.split("=", 1) for token in args[1:])
        timeout = float(options.get("timeout", "300"))
    except ValueError:
        raise ValueError(USAGE) from None
    if (len(args) != 1 + len(options) or set(options) - {"preview", "timeout"}
            or options.get("preview", "1") != "1" or not math.isfinite(timeout) or timeout <= 0
            or not all(abs(v) <= flight_route.MAP_COORD_LIMIT for v in (x, y))):
        raise ValueError(USAGE)
    return (x, y), "preview" in options, timeout


def _route(terrain, map_id, start, goal, length):
    data = terrain.default_data_dir() if terrain else None
    models = flight_route.model_data(terrain) if data else None
    if models is None:
        return "surface_data_unavailable", None

    distances, points = [], []
    crossed = False
    steps = math.ceil(length)
    for i in range(steps + 1):
        x, y = (a + (b - a) * i / steps for a, b in zip(start, goal))
        column = water.column_at(data, map_id, x, y)
        if column:
            crossed = True
            z = column[1]
            if not i and start[2] < z - .5:
                return "submerged", None
        else:
            ground = water.ground_at(data, map_id, x, y)
            if ground is None or not math.isfinite(ground):
                return "surface_data_unavailable", None
            z = terrain.height(map_id, x, y, z=ground)
            if z is None or not math.isfinite(z) or abs(z - ground) > 1.0:
                return "bank_unavailable", None
            # The mesh can sit above a sloping bank near a water tile.
            # Check its walkability but follow the surface down to the shore.
            z = max(ground, min(z, ground + .15))

        if not i and abs(z - start[2]) > 1:
            return "off_surface", None
        point = (x, y, z) if i else start
        if points:
            if abs(point[2] - points[-1][2]) > 1:
                return "surface_discontinuity", None
            if flight_route.model_hit(models, map_id, points[-1], point) is not None:
                return "model_blocks_path", None
        distances.append(length * i / steps)
        points.append(point)
    if not crossed:
        return "no_water", None
    return None, (distances, points)


def execute(world, args, terrain):
    goal, preview, timeout = _parse(args)
    play, start = world.play, world.pos

    def granted():
        return bool(play.movement_effects.flags & movement_effects.WATER_WALKING)

    result = {"map_id": world.map_id, "start": start, "goal": goal, "preview": preview,
              "water_walking": granted(), "movement_sent": False}
    if reason := foot_path.blocked(world):
        return dict(result, status=reason)
    if not preview and not granted():
        return dict(result, status="water_walking_required")
    speed = play.run_speed()
    if speed <= 0:
        return dict(result, status="cannot_move")
    length = math.dist(start[:2], goal)
    if length < .02:
        return dict(result, status="in_range")
    try:
        reason, route = _route(terrain, world.map_id, start, goal, length)
    except flight_route.COLLISION_ERRORS + (RuntimeError,):
        return dict(result, status="surface_data_unavailable")
    if reason:
        return dict(result, status=reason)
    distances, points = route
    result.update(destination=points[-1], yards=round(length, 3), yards_per_second=speed,
                  duration_ms=round(1000 * length / speed))
    if preview:
        return dict(result, status="ready")

    facing = math.atan2(goal[1] - start[1], goal[0] - start[0]) % math.tau
    result.update(foot_path.follow(world, distances, points, "forward", facing, play.run_speed,
                  stop_reason=lambda: None if granted() else "water_walking_lost", timeout=timeout))
    return dict(result, water_walking=granted())
