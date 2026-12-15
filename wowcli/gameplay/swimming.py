"""Swim between submerged points in open water."""

from contextlib import contextmanager
import math
import time

from navpath import water
from wowcli.gameplay import flight_route
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 300.0
SWIMMING = 0x100000
HEARTBEAT = 0.25
FLOOR_CLEARANCE = 0.5
SURFACE_CLEARANCE = 0.25


def _submerged_status(data, map_id, x, y, z):
    column = water.column_at(data, map_id, x, y)
    if column is None:
        return "water_path_unavailable"
    bottom, surface = column
    if not bottom + FLOOR_CLEARANCE <= z <= surface - SURFACE_CLEARANCE:
        return "submerged_path_unavailable"
    return "ready"


def path_status(data, collision, map_id, start, goal):
    for point in (start, goal):
        status = _submerged_status(data, map_id, *point)
        if status != "ready":
            return status
    count = max(1, math.ceil(math.dist(start, goal) / 2))
    for i in range(1, count):
        point = tuple(a + (b - a) * i / count for a, b in zip(start, goal))
        status = _submerged_status(data, map_id, *point)
        if status != "ready":
            return status
    if flight_route.model_hit(collision, map_id, start, goal) is not None:
        return "model_blocks_path"
    return "ready"


@contextmanager
def movement_mode(world):
    saved_flags = world.play.extra_move_flags
    world.play.extra_move_flags |= SWIMMING
    try:
        yield
    finally:
        world.play.extra_move_flags = saved_flags


def follow_segment(world, goal, deadline):
    """Swim a segment whose terrain and model clearance have already been checked."""
    play = world.play
    start = world.pos
    dx, dy, dz = (b - a for a, b in zip(start, goal))
    heading = math.atan2(dy, dx) % math.tau if dx or dy else world.orientation
    pitch = math.atan2(dz, math.hypot(dx, dy))
    distance = math.dist(start, goal)
    covered = 0.0
    if distance <= 0.02:
        return "arrived"

    map_id, correction = world.map_id, play.pos_corrected

    def position_changed():
        return world.map_id != map_id or play.pending_worldport is not None or play.pos_corrected != correction

    with movement_mode(world):
        try:
            world.move_forward(start, heading, start=True, pitch=pitch)
            world._observe_walk_area_triggers()
            while covered < distance:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return "timed_out"
                speed = play.swim_speed()
                if speed <= 0:
                    return "movement_locked"
                step = min(HEARTBEAT, (distance - covered) / speed, remaining)
                world.pump(step)
                if position_changed():
                    return "position_changed"
                if play.is_dead():
                    return "character_unavailable"
                next_speed = play.swim_speed()
                if play.rooted or next_speed <= 0:
                    return "movement_locked"
                covered = min(distance, covered + step * min(speed, next_speed))
                point = tuple(a + (b - a) * covered / distance for a, b in zip(start, goal))
                world.move_forward(point, heading, pitch=pitch)
                crossed = world._observe_walk_area_triggers()
                if crossed and covered == distance:
                    # A trigger at the endpoint can transfer the character after its final movement update.
                    world.pump(min(HEARTBEAT, max(0.0, deadline - time.monotonic())))
                    if position_changed():
                        return "position_changed"
                    if play.is_dead():
                        return "character_unavailable"
            return "arrived"
        finally:
            if world.map_id == map_id and play.pending_worldport is None and not play.is_dead():
                world.move_stop()


def move_to(world, goal, deadline, terrain):
    data = terrain.default_data_dir() if terrain is not None else None
    collision = flight_route.model_data(terrain) if data else None
    if collision is None:
        return "swim_data_unavailable"
    try:
        status = path_status(data, collision, world.map_id, world.pos, goal)
    except flight_route.COLLISION_ERRORS:
        return "swim_data_unavailable"
    if status != "ready":
        return status
    return follow_segment(world, goal, deadline)


def _blocked(world):
    play = world.play
    if (world.map_id is None or world.pos is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or play.vehicle or world.on_transport or play.flight.airborne):
        return "character_unavailable"
    if play.rooted or play.swim_speed() <= 0:
        return "movement_locked"
    return None


def execute(world, args, terrain):
    positional = list(args)
    timeout = DEFAULT_TIMEOUT
    if positional and positional[-1].startswith("timeout="):
        timeout = float(positional.pop().partition("=")[2])
    usage = "usage: swim-to X,Y,Z [timeout=SECONDS]"
    if len(positional) != 1 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(usage)
    goal = tuple(map(float, positional[0].split(",")))
    if len(goal) != 3 or not all(math.isfinite(value) for value in goal):
        raise ValueError(usage)

    status = _blocked(world) or move_to(world, goal, time.monotonic() + timeout, terrain)
    emit_data(world, "swim_result", {"status": status, "map_id": world.map_id,
                                     "destination": goal, "position": world.pos})

def _timer_status(world, timer):
    active = world.environment.timers.get(timer)
    return active[0]["status"] if active is not None else None


def surface(world, args, terrain):
    usage = "usage: swim-surface [timeout=SECONDS]"
    if len(args) > 1 or args and not args[0].startswith("timeout="):
        raise ValueError(usage)
    timeout = float(args[0].partition("=")[2]) if args else DEFAULT_TIMEOUT
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(usage)
    deadline = time.monotonic() + timeout

    status = _blocked(world)
    before = _timer_status(world, 1)
    floor = surface_z = goal = None
    if status is None:
        data = terrain.default_data_dir() if terrain is not None else None
        if data is None:
            status = "swim_data_unavailable"
        else:
            try:
                column = water.column_at(data, world.map_id, *world.pos[:2])
            except flight_route.COLLISION_ERRORS:
                status = "swim_data_unavailable"
            else:
                if column is None:
                    status = "water_path_unavailable"
                else:
                    floor, surface_z = column

    if status is None:
        x, y, z = world.pos
        goal = (x, y, surface_z - SURFACE_CLEARANCE)
        if not floor + FLOOR_CLEARANCE <= z <= surface_z + 0.5 or goal[2] < floor + FLOOR_CLEARANCE:
            status = "submerged_path_unavailable"
        elif z >= goal[2]:
            status = "already_at_surface"
        else:
            status = move_to(world, goal, deadline, terrain)
            if status == "arrived":
                status = "surfaced"

    breath = _timer_status(world, 1)
    if status in ("surfaced", "already_at_surface") and "draining" in (before, breath):
        play = world.play
        map_id, correction = world.map_id, play.pos_corrected

        def moved():
            return world.map_id != map_id or play.pending_worldport is not None or play.pos_corrected != correction

        remaining = deadline - time.monotonic()
        if breath == "draining" and remaining > 0:
            play._wait(lambda: moved() or _timer_status(world, 1) != "draining", min(1.5, remaining))
            breath = _timer_status(world, 1)
        if moved():
            status = "position_changed"
        elif play.is_dead():
            status = "character_unavailable"
        elif breath in ("draining", "paused"):
            status = "breath_unconfirmed"
        elif breath is None:
            breath = "stopped"

    emit_data(world, "swim_surface_result", {
        "status": status, "map_id": world.map_id, "position": world.pos, "destination": goal,
        "surface_z": surface_z, "breath": breath, "fatigue": _timer_status(world, 0),
    })
