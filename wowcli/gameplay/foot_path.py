"""Shared control checks and distance sampling for movement along a straight line."""

import math
from bisect import bisect_left
from time import monotonic

from wowcli.gameplay import mounts


SIDE_TOLERANCE = 0.20
HEARTBEAT = 0.10


def forward_track(origin, heading, path):
    """Keep the forward portion of a sampled navmesh path, before its first detour."""
    if not path or math.dist(origin[:2], path[0][:2]) > SIDE_TOLERANCE:
        return [0.0], [origin]
    if abs(path[0][2] - origin[2]) > 1.0:
        return [0.0], [origin]

    cos, sin = math.cos(heading), math.sin(heading)
    distances, points = [0.0], [origin]
    for x, y, z in path[1:]:
        dx, dy = x - origin[0], y - origin[1]
        forward = dx * cos + dy * sin
        step = forward - distances[-1]
        if (step <= 0.0 or abs(dy * cos - dx * sin) > SIDE_TOLERANCE
                or abs(z - points[-1][2]) > step + 0.5):
            break
        distances.append(forward)
        points.append((x, y, z))
    return distances, points


def blocked(world, *, allowed_move_flags=0, allow_root=False):
    play = world.play
    player = play.me()
    if (not player or world.pos is None or world.map_id is None
            or play.pending_worldport is not None or world._mguid() != world.char_guid):
        return "character_unavailable"
    if play.is_dead():
        return "dead"
    if play.control.movement.suspended(world):
        return "movement_locked"
    if play.rooted and not allow_root:
        return "rooted"
    if play.vehicle or world.on_transport or play.on_taxi() or play.flight.airborne:
        return "not_on_foot"
    if player.unit_flags & mounts.UNIT_FLAG_MOUNT:
        return "mounted"
    if (play.own_spline is not None or play.roll.active or play.knockback.active
            or play.extra_move_flags & ~allowed_move_flags or play.movement_force.active):
        return "movement_busy"
    return None


def sample(distances, points, distance):
    i = bisect_left(distances, distance, lo=1)
    left, right = distances[i - 1:i + 1]
    fraction = (distance - left) / (right - left)
    return tuple(a + (b - a) * fraction for a, b in zip(points[i - 1], points[i]))


def follow(world, distances, points, direction, facing, speed, *, stop_reason=None, timeout=None,
           allowed_move_flags=0, start_action=None, start_after_step=False, stop_at_end=True):
    """Follow a validated line at current speed. Never stop at a stale position."""
    play, map_id, length = world.play, world.map_id, distances[-1]
    arrival, correction = play.teleport_arrival, play.pos_corrected

    def changed():
        return (world.play is not play or world.map_id != map_id or play.teleport_arrival is not arrival
                or play.pos_corrected != correction or blocked(world, allowed_move_flags=allowed_move_flags))

    moved = 0.0
    last = monotonic()
    deadline = None if timeout is None else last + timeout
    reason = None
    world.move_direction(direction, points[0], facing, start=True)
    try:
        if start_action is not None and not start_after_step:
            start_action()
            start_action = None
        while moved < length:
            current = speed()
            if current <= 0:
                break
            dt = min(HEARTBEAT, (length - moved) / current)
            if deadline is not None:
                dt = min(dt, deadline - last)
                if dt <= 0:
                    reason = "timed_out"
                    break
            world.pump(dt)
            if changed():
                break
            if stop_reason:
                reason = stop_reason()
                if reason:
                    break
            # Include packet-processing time without jumping ahead after a stall.
            now = monotonic()
            elapsed = min(HEARTBEAT * 1.5, max(dt, now - last))
            last = now
            # A speed reduction may have arrived during this heartbeat.
            pace = min(current, speed())
            if pace <= 0:
                break
            moved = min(length, moved + elapsed * pace)
            if length - moved < 1e-6:
                moved = length
            world.move_direction(direction, sample(distances, points, moved), facing)
            if start_action is not None:
                start_action()
                start_action = None
            if world._observe_walk_area_triggers():
                world.pump(HEARTBEAT)
                if changed():
                    break
                if stop_reason:
                    reason = stop_reason()
                    if reason:
                        break
    finally:
        if not changed() and (stop_at_end or moved < length or reason is not None):
            world.move_stop(strafe=direction in ("left", "right"))
    status = "moved" if moved == length and not changed() else "interrupted"
    return {"status": reason or status, "position": world.pos, "moved_yards": round(moved, 3), "movement_sent": True}
