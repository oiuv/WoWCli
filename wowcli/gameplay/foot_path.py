"""Shared control checks and distance sampling for movement along a straight line."""

import math
from bisect import bisect_left

from wowcli.gameplay import mounts


SIDE_TOLERANCE = 0.20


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


def blocked(world):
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


def sample(distances, points, distance):
    i = bisect_left(distances, distance, lo=1)
    left, right = distances[i - 1:i + 1]
    fraction = (distance - left) / (right - left)
    return tuple(a + (b - a) * fraction for a, b in zip(points[i - 1], points[i]))
