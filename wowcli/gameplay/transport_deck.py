"""Movement across the collision surface of a world transport."""

import math

from wowcli.gameplay.vehicles import passenger_pose


_STEP = 0.85
_MAX_STEP_UP = 0.95
_MAX_STEP_DOWN = 0.95
_WALK_SPEED = 4.0
_STOP_RANGE = 2.2


def model_ray(collision, display_id, scale):
    return lambda a, b: collision.object_surface_hit(display_id, (0, 0, 0), 0, scale, a, b)


def supported_path(hit, start, target, stop_range=0.0):
    """Find a direct deck path with a supported floor and a clear standing corridor."""
    distance = math.dist(start[:2], target[:2])
    if math.dist(start, target) <= stop_range:
        return ()
    if distance <= stop_range:
        return None

    travel = distance - stop_range
    samples = math.ceil(travel / _STEP)
    points = []
    previous = start
    for step in range(1, samples + 1):
        fraction = travel * step / (distance * samples)
        x, y = (a + (b - a) * fraction for a, b in zip(start[:2], target[:2]))
        top, bottom = (x, y, previous[2] + _MAX_STEP_UP), (x, y, previous[2] - _MAX_STEP_DOWN)
        floor = hit(top, bottom)
        if floor is None:
            return None
        point = (x, y, top[2] - floor)
        for height in (0.95, 1.65):
            a = (*previous[:2], previous[2] + height)
            b = (x, y, point[2] + height)
            if hit(a, b) is not None:
                return None
        points.append(point)
        previous = point
    return points


def approach_path(collision, display_id, scale, start, target):
    return supported_path(model_ray(collision, display_id, scale), start, target, _STOP_RANGE)


def in_reach(world, objects, radius, pred=None, exclude=()):
    """Compare passenger offsets. World coordinates may predate the ship's departure."""
    def distance(obj):
        return math.dist(world.transport_local[:3], obj.deck_attachment[1][:3])

    aboard = (obj for obj in objects if obj.deck_attachment and obj.deck_attachment[0] == world.transport_guid
              and obj.guid not in exclude and (pred is None or pred(obj)) and distance(obj) <= radius)
    return min(aboard, key=distance, default=None)


def world_frame(position, orientation, offset):
    """Derive a transport pose from a passenger's paired world and local sample."""
    heading = (orientation - offset[3]) % math.tau
    displacement, _ = passenger_pose((0, 0, 0), heading, (*offset[:3], 0))
    origin = tuple(a - b for a, b in zip(position, displacement))
    return origin, heading


def walk(world, points, frame, blocked, *, speed_limit=_WALK_SPEED):
    """Walk in deck coordinates while encoding the matching realm movement packets."""
    if not points:
        return blocked()
    guid = world.transport_guid
    speed = min(speed_limit, world.play.run_speed())
    if speed <= 0:
        return "movement_locked"

    def send(point, facing, *, start=False):
        world.transport_local = (*point, facing)
        position, heading = passenger_pose(*frame(), world.transport_local)
        world.move_forward(position, heading, start=start)

    previous = world.transport_local[:3]
    facing = math.atan2(points[0][1] - previous[1], points[0][0] - previous[0]) % math.tau
    if error := blocked():
        return error
    send(previous, facing, start=True)
    try:
        for point in points:
            world.pump(math.dist(previous, point) / speed)
            if error := blocked():
                return error
            send(point, facing)
            previous = point
    finally:
        if world.on_transport and world.transport_guid == guid and not world.play.vehicle:
            world.move_stop()
    return None
