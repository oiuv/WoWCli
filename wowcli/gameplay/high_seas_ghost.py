"""Opt-in ghost return from the High Seas graveyard to the starting ship."""

import math
import time

from navpath import nav, water
from wowcli.gameplay import flight_route, high_seas
from wowcli.gameplay.death_recovery import RECLAIM_RADIUS, WATER_WALKING
from wowcli.gameplay.knockback import GRAVITY
from wowcli.session import emit_data


_JUMP_SPEED = 7.955547
_EDGE = (2178., -4217., 20.313)
_SEA = 0.04
_TURN = (2377., -4177., _SEA)
_NET = (2440.59, -4083.18, _SEA)  # Alongside GO 216076 on the starting ship.


def _arc(collision, start, speed):
    """Check a running jump off the rail before leaving the deck."""
    if math.dist(start, _EDGE) > 0.7 or not 0. < speed <= 12.:
        return None
    duration = (_JUMP_SPEED + math.sqrt(_JUMP_SPEED**2 + 2 * GRAVITY * (start[2] - _SEA))) / GRAVITY
    steps = math.ceil(duration / .12)
    points = []
    previous = start
    for i in range(1, steps + 1):
        t = duration * i / steps
        point = (start[0] + speed * t, start[1], start[2] + _JUMP_SPEED * t - GRAVITY * t**2 / 2)
        if flight_route.model_hit(collision, high_seas.MAP, previous, point):
            return None
        points.append((t, point))
        previous = point
    return points


def _clear(data, collision, start, end):
    count = max(1, math.ceil(math.dist(start, end) / 2))
    for i in range(count + 1):
        x, y, z = (a + (b - a) * i / count for a, b in zip(start, end))
        column = water.column_at(data, high_seas.MAP, x, y)
        if not column or column[0] >= column[1] or abs(column[1] - z) > .20:
            return False
    return flight_route.model_hit(collision, high_seas.MAP, start, end) is None


def _route(data, collision, start):
    if _clear(data, collision, start, _NET):
        return (_NET,)
    if _clear(data, collision, start, _TURN) and _clear(data, collision, _TURN, _NET):
        return (_TURN, _NET)
    return None


def _active(world):
    play = world.play
    return (world.map_id == high_seas.MAP and play.pending_worldport is None
            and play.is_ghost() and not play.vehicle and not world.on_transport
            and not play.rooted and world._mguid() == world.char_guid)


def _jump(world, samples, speed, changed):
    world.play.posture.stand_for_movement(world)
    world.move_fall(world.pos, 0., 0, speed, jump=True, vertical_speed=_JUMP_SPEED)
    previous = 0.
    for i, (t, point) in enumerate(samples):
        world.pump(t - previous)
        if changed():
            return False
        world.move_fall(point, 0., round(t * 1000), speed, landed=i == len(samples) - 1,
                        vertical_speed=_JUMP_SPEED)
        previous = t
    world.move_stop()
    world.pump(.3)
    return not changed()


def _walk(world, goal, deadline, changed):
    start = world.pos
    distance = math.dist(start, goal)
    heading = math.atan2(goal[1] - start[1], goal[0] - start[0]) % math.tau
    covered = 0.
    world.move_forward(start, heading, start=True)
    try:
        while covered < distance:
            dt = min(.25, deadline - time.monotonic())
            speed = world.play.run_speed()
            if dt <= 0:
                return "timed_out"
            if speed <= 0:
                return "movement_locked"
            world.pump(dt)
            if changed():
                return "movement_interrupted"
            covered = min(distance, covered + dt * min(speed, world.play.run_speed()))
            point = tuple(a + (b - a) * covered / distance for a, b in zip(start, goal))
            world.move_forward(point, heading)
    finally:
        if not changed():
            world.move_stop()
    return None


def return_to_ship(world, body, timeout):
    """Approach the body from the water. Reclaim remains a separate request."""
    if not _active(world) or math.dist(body, _NET) >= RECLAIM_RADIUS:
        return "water_route_unavailable"
    deadline = time.monotonic() + timeout
    data = nav.default_data_dir()
    collision = flight_route.model_data(nav) if data else None
    if not collision:
        return "water_data_unavailable"
    play = world.play
    saved = play.extra_move_flags
    # Player::BuildPlayerRepop grants water walking to the released ghost.
    play.extra_move_flags |= WATER_WALKING
    try:
        if abs(world.pos[2] - _SEA) > .2:
            result = play.walk_to(lambda: _EDGE, .35, "corpse-return", [], timeout=timeout,
                                  fail="return", require_path=True, abort_fn=lambda: not _active(world))
            if result != "ok" or not _active(world):
                return "deck_unreachable"
        correction = play.pos_corrected

        def changed():
            return play.pos_corrected != correction or not _active(world)

        speed = play.run_speed()
        try:
            samples = None
            if abs(world.pos[2] - _SEA) > .2:
                samples = _arc(collision, world.pos, speed)
                if not samples:
                    return "jump_clearance_unconfirmed"
            route = _route(data, collision, samples[-1][1] if samples else world.pos)
        except flight_route.COLLISION_ERRORS:
            return "water_data_unavailable"
        if not route:
            return "water_route_unavailable"
        if samples:
            if time.monotonic() + samples[-1][0] + .3 > deadline:
                return "timed_out"
            if not _jump(world, samples, speed, changed):
                return "movement_interrupted"
        emit_data(world, "corpse_return_progress", {"status": "on_water", "position": world.pos})
        for goal in route:
            error = _walk(world, goal, deadline, changed)
            if error:
                return error
        world.pump(.35)
        if changed():
            return "movement_interrupted"
        return "in_range" if math.dist(world.pos, body) < RECLAIM_RADIUS else "not_in_range"
    finally:
        play.extra_move_flags = saved
