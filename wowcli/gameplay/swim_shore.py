"""Swim to a checked outdoor bank and continue on foot."""

from itertools import accumulate, pairwise
import math
from time import monotonic

from navpath import water
from wowcli.gameplay import flight_route, foot_path, swimming


DEFAULT_TIMEOUT = 30.0
SAMPLE_YARDS = 0.5
USAGE = "usage: swim-ashore X,Y [preview=1] [timeout=SECONDS]"


def _parse(args):
    if not args:
        raise ValueError(USAGE)
    try:
        x, y = map(float, args[0].split(","))
        options = dict(token.split("=", 1) for token in args[1:])
        timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    except ValueError:
        raise ValueError(USAGE) from None
    if (len(args) != 1 + len(options) or set(options) - {"preview", "timeout"}
            or options.get("preview", "1") != "1" or not math.isfinite(timeout) or timeout <= 0
            or not all(abs(v) <= flight_route.MAP_COORD_LIMIT for v in (x, y))):
        raise ValueError(USAGE)
    return (x, y), "preview" in options, timeout


def _shore_z(bottom, surface):
    return max(bottom + flight_route.LANDING_LIFT, surface - swimming.SURFACE_CLEARANCE)


def _profile(terrain, map_id, start, goal, deadline):
    data = terrain.default_data_dir() if terrain else None
    models = flight_route.model_data(terrain) if data else None
    if models is None:
        return "surface_data_unavailable", None

    column = water.column_at(data, map_id, *start[:2])
    if column is None or not column[0] <= start[2] <= column[1] + 0.25:
        return "start_not_in_water", None
    if water.column_at(data, map_id, *goal) is not None:
        return "destination_in_water", None

    ascent = (*start[:2], max(start[2], _shore_z(*column)))
    if ascent != start and flight_route.model_hit(models, map_id, start, ascent) is not None:
        return "model_blocks_path", None

    points = [ascent]
    bank = None
    length = math.dist(start[:2], goal)
    steps = math.ceil(length / SAMPLE_YARDS)
    for i in range(1, steps + 1):
        if monotonic() >= deadline:
            return "timed_out", None
        x, y = tuple(a + (b - a) * i / steps for a, b in zip(start, goal)) if i < steps else goal
        column = water.column_at(data, map_id, x, y)
        if column is not None:
            if bank is not None:
                return "water_after_bank", None
            z = _shore_z(*column)
        else:
            ground = water.ground_at(data, map_id, x, y)
            if ground is None or not math.isfinite(ground):
                return "surface_data_unavailable", None
            level = terrain.height(map_id, x, y, z=ground)
            if level is None or not math.isfinite(level) or abs(level - ground) > 1.0:
                return "bank_unavailable", None
            z = max(ground, min(level, ground + flight_route.LANDING_LIFT))
            if bank is None:
                bank = i

        point = (x, y, z)
        previous = points[-1]
        if abs(z - previous[2]) > length / steps + flight_route.LANDING_LIFT:
            return "surface_discontinuity", None
        if flight_route.model_hit(models, map_id, previous, point) is not None:
            return "model_blocks_path", None
        points.append(point)

    return None, (points[:bank + 1], points[bank:])


def _follow(world, points, facing, speed, deadline, *, allowed_move_flags=0):
    remaining = deadline - monotonic()
    if remaining <= 0:
        return {"status": "timed_out", "movement_sent": False}
    if reason := foot_path.blocked(world, allowed_move_flags=allowed_move_flags):
        return {"status": reason, "movement_sent": False}
    if speed() <= 0:
        return {"status": "movement_locked", "movement_sent": False}
    distances = list(accumulate((math.dist(a, b) for a, b in pairwise(points)), initial=0.0))
    return foot_path.follow(world, distances, points, "forward", facing, speed, timeout=remaining,
                            allowed_move_flags=allowed_move_flags)


def execute(world, args, terrain):
    goal, preview, timeout = _parse(args)
    deadline = monotonic() + timeout
    start, play = world.pos, world.play
    result = {"map_id": world.map_id, "start": start, "goal": goal, "preview": preview,
              "movement_sent": False}

    def finish(status, phase=None):
        return dict(result, status=status, phase=phase, position=world.pos)

    if reason := foot_path.blocked(world):
        return finish(reason)
    if math.dist(start[:2], goal) < 0.02:
        return finish("destination_too_close")
    try:
        reason, profile = _profile(terrain, world.map_id, start, goal, deadline)
    except flight_route.COLLISION_ERRORS + (RuntimeError,):
        return finish("surface_data_unavailable")
    if reason:
        return finish(reason)
    if monotonic() >= deadline:
        return finish("timed_out")
    wet, dry = profile
    result.update(ascent=wet[0], bank=dry[0], destination=dry[-1])
    if preview:
        return finish("ready")
    if play.swim_speed() <= 0 or play.run_speed() <= 0:
        return finish("movement_locked")

    if math.dist(start, wet[0]) > 0.02:
        result["movement_sent"] = True
        status = swimming.follow_segment(world, wet[0], deadline)
        if status != "arrived":
            return finish(status, "ascent")
    # Start the next leg at the actual position if the ascent was negligible.
    wet[0] = world.pos
    facing = math.atan2(goal[1] - start[1], goal[0] - start[0]) % math.tau
    with swimming.movement_mode(world):
        swam = _follow(world, wet, facing, play.swim_speed, deadline, allowed_move_flags=swimming.SWIMMING)
    result["movement_sent"] |= swam["movement_sent"]
    if swam["status"] != "moved":
        return finish(swam["status"], "swim")

    if len(dry) > 1:
        walked = _follow(world, dry, facing, play.run_speed, deadline)
        if walked["status"] != "moved":
            if not walked["movement_sent"] and not foot_path.blocked(world):
                world.move_stop()
            return finish(walked["status"], "ground")
    else:
        world.move_stop()
    return finish("ashore", "ground")
