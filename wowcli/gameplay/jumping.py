"""Preview and perform an ordinary jump in place or along the current heading."""

import math

from navpath import water
from wowcli.gameplay import flight_route, knockback, mounts


USAGE = "usage: jump [forward] [preview=1]"
JUMP_SPEED = 7.955547
MAX_DROP = 2.0


def _blocked(world):
    play = world.play
    player = play.me()
    if (not player or world.pos is None or world.map_id is None
            or play.pending_worldport is not None or world._mguid() != world.char_guid):
        return "character_unavailable"
    if play.is_dead():
        return "dead"
    if play.rooted:
        return "rooted"
    if play.vehicle or world.on_transport or play.on_taxi() or play.flight.airborne:
        return "not_on_foot"
    if player.unit_flags & mounts.UNIT_FLAG_MOUNT:
        return "mounted"
    if (play.own_spline is not None or play.roll.active or play.knockback.active
            or play.extra_move_flags or play.movement_force.active):
        return "movement_busy"
    return None


def _walkable(terrain, map_id, point):
    # Ground walking sends the mesh height with a small offset.
    levels = terrain.height(map_id, *point[:2], all_levels=True)
    return any(abs(level - point[2]) <= 0.9 for level in levels or ())


def _supported(data, collision, map_id, point):
    x, y, z = point
    column = water.column_at(data, map_id, x, y)
    if column and column[0] <= z < column[1]:
        return False
    floor = collision.first_hit(map_id, (x, y, z + 0.25), (x, y, z - 1.0))
    if floor:
        return True
    ground = water.ground_at(data, map_id, x, y)
    return ground is not None and -0.15 <= z - ground <= 1.0



def clear_arc(collision, map_id, start, end, heading, duration):
    """Sample an ordinary jump with clearance for the head and both sides."""
    dx, dy = end[0] - start[0], end[1] - start[1]
    offsets = [(-math.sin(heading) * w, math.cos(heading) * w, h)
               for w in (-.38, 0., .38) for h in (.05, .9, 2.)]
    previous = start
    samples = []
    steps = math.ceil(duration / .05)
    for i in range(1, steps + 1):
        t = duration * i / steps
        point = (start[0] + dx * i / steps, start[1] + dy * i / steps,
                 start[2] + JUMP_SPEED * t - knockback.GRAVITY * t * t / 2)
        if i == steps:
            point = end
        for offset in offsets:
            a = tuple(x + d for x, d in zip(previous, offset))
            b = tuple(x + d for x, d in zip(point, offset))
            if collision.first_hit(map_id, a, b):
                return None
        samples.append((t, point))
        previous = point
    return samples


def _plan(terrain, map_id, origin, heading, speed):
    if not terrain or not (data := terrain.default_data_dir()):
        return "navigation_unavailable", None
    try:
        collision = flight_route.model_data(terrain)
        if not collision:
            return "collision_unavailable", None
        if not _walkable(terrain, map_id, origin) or not _supported(data, collision, map_id, origin):
            return "ground_unknown", None
        launch = knockback.Launch(0, 0, speed, -JUMP_SPEED, math.sin(heading), math.cos(heading))
        target = knockback.landing(collision, map_id, origin, launch, data)
        if not target:
            return "landing_unknown", None
        duration, destination = target
        if origin[2] - destination[2] > MAX_DROP or not _walkable(terrain, map_id, destination):
            return "unsafe_landing", None
        samples = clear_arc(collision, map_id, origin, destination, heading, duration)
        return ("ready", samples) if samples else ("blocked", None)
    except terrain.NavError:
        return "navigation_unavailable", None
    except flight_route.COLLISION_ERRORS:
        return "collision_unavailable", None


def execute(world, args, terrain):
    preview = args[-1:] == ["preview=1"]
    mode = args[:-1] if preview else args
    if mode not in ([], ["forward"]):
        raise ValueError(USAGE)
    play, origin, map_id = world.play, world.pos, world.map_id
    heading = world.orientation
    result = {"map_id": map_id, "start": origin, "orientation": heading, "preview": preview,
              "mode": "forward" if mode else "in_place", "movement_sent": False}
    if reason := _blocked(world):
        return dict(result, status=reason)
    speed = min(7.0, play.run_speed()) if mode else 0.0
    if mode and speed <= 0:
        return dict(result, status="cannot_run")

    status, samples = _plan(terrain, map_id, origin, heading, speed)
    if not samples:
        return dict(result, status=status)
    duration, destination = samples[-1]
    result.update(expected_landing=destination, duration_ms=round(duration * 1000),
                  distance=round(math.dist(origin[:2], destination[:2]), 3))
    if preview:
        return dict(result, status="ready")

    correction = play.pos_corrected
    play.posture.stand_for_movement(world)
    world.move_fall(origin, heading, 0, speed, jump=True, vertical_speed=JUMP_SPEED)
    result["movement_sent"] = True
    previous = 0.0
    for elapsed, point in samples:
        world.pump(elapsed - previous)
        if world.map_id != map_id or play.pos_corrected != correction or _blocked(world):
            return dict(result, status="interrupted", position=world.pos)
        world.move_fall(point, heading, round(elapsed * 1000), speed,
                        landed=elapsed == duration, vertical_speed=JUMP_SPEED)
        previous = elapsed
    world.move_stop()
    return dict(result, status="landed", position=world.pos)
