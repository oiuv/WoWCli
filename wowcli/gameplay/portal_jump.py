"""Checked jumps through the Molten Core window and the Dalaran well (18414)."""

import math

from navpath import nav
from wowcli.gameplay import flight_route
from wowcli.gameplay.knockback import GRAVITY


WINDOW = 3528
MOLTEN_CORE = 409
WELL = 5273
WELL_RIM = (5885.4, 652.98, 648.61)
_JUMP_SPEED = 7.955547


def is_window(portal):
    return (portal.source_map == 0 and portal.target_map == MOLTEN_CORE
            and getattr(getattr(portal, "trigger", None), "id", None) == WINDOW)


def is_well(portal):
    return (portal.source_map == portal.target_map == 571
            and getattr(getattr(portal, "trigger", None), "id", None) == WELL)


def required(portal):
    return is_window(portal) or is_well(portal)


def _point(trigger, across, height):
    # Stay in the narrow opening, slightly off the center of the rotated box.
    x, y, z = trigger.center
    c, s = math.cos(trigger.yaw), math.sin(trigger.yaw)
    return x - .06 * c - across * s, y - .06 * s + across * c, z + height


def _landing(collision, trigger):
    if trigger.id == WELL:
        # Plan a complete descent in case the realm does not transfer the character.
        x, y, z = trigger.center
        hit = collision.first_hit(trigger.map_id, (x, y, z + 5), (x, y, z - 8))
        if hit and abs(hit.point[2] - 633.65) < .2:
            return hit.point
        return None
    # The sill is just beyond the trigger. Never plan a fall into the lava.
    hit = collision.first_hit(0, _point(trigger, .435, .25), _point(trigger, .435, -2.))
    if hit and abs(hit.point[2] - (trigger.center[2] - 1.18)) < .2:
        return hit.point
    return None


def _arc(collision, trigger, start, end, speed):
    dx, dy, dz = (b - a for a, b in zip(start, end))
    discriminant = _JUMP_SPEED ** 2 - 2 * GRAVITY * dz
    if discriminant <= 0:
        return None
    duration = (_JUMP_SPEED + math.sqrt(discriminant)) / GRAVITY
    horizontal = math.hypot(dx, dy) / duration
    if not 0 < horizontal <= min(7., speed):
        return None
    heading = math.atan2(dy, dx) % math.tau
    # Check the center of the body and both sides through the opening.
    offsets = [(-math.sin(heading) * w, math.cos(heading) * w, h)
               for w in (-.38, 0., .38) for h in (.05, .9, 2.)]
    previous = start
    samples = []
    steps = math.ceil(duration / .05)
    for i in range(1, steps + 1):
        t = duration * i / steps
        point = (start[0] + dx * i / steps, start[1] + dy * i / steps,
                 start[2] + _JUMP_SPEED * t - GRAVITY * t * t / 2)
        for offset in offsets:
            a = tuple(x + d for x, d in zip(previous, offset))
            b = tuple(x + d for x, d in zip(point, offset))
            if collision.first_hit(trigger.map_id, a, b):
                return None
        samples.append((t, point))
        previous = point
    if any(trigger.contains(point) for _, point in samples):
        return heading, horizontal, samples
    return None


def jump(world, trigger, remaining):
    """Walk to the launch point, then let ordinary movement report trigger edges."""
    play = world.play

    def interrupted():
        return (world.map_id != trigger.map_id or play.pending_worldport is not None or play.is_dead() or play.rooted
                or play.vehicle or world.on_transport or play.flight.airborne or play.on_taxi()
                or world._mguid() != world.char_guid)

    if interrupted():
        return "character_unavailable"
    try:
        collision = flight_route.model_data(nav)
        if not collision or not (landing := _landing(collision, trigger)):
            return "jump_clearance_unconfirmed"
    except flight_route.COLLISION_ERRORS:
        return "jump_clearance_unconfirmed"

    start = WELL_RIM if trigger.id == WELL else _point(trigger, -1.40, -1.9)
    if not remaining():
        return "timed_out"
    result = play.walk_to(lambda: start, .12, "travel-to", [], timeout=remaining(), fail="return",
                          abort_fn=interrupted, require_path=True, allow_ground_links=False, stop_on_transfer=True)
    if not remaining():
        return "timed_out"
    if interrupted():
        return "jump_interrupted"
    if result != "ok" or math.dist(world.pos[:2], start[:2]) > .15 or abs(world.pos[2] - start[2]) > .7:
        return "entrance_unreachable"
    try:
        arc = _arc(collision, trigger, world.pos, landing, play.run_speed())
    except flight_route.COLLISION_ERRORS:
        return "jump_clearance_unconfirmed"
    if not arc:
        return "jump_clearance_unconfirmed"
    heading, speed, samples = arc
    if remaining() < samples[-1][0] + .2:
        return "timed_out"

    correction = play.pos_corrected
    play.posture.stand_for_movement(world)
    world.move_fall(world.pos, heading, 0, speed, jump=True, vertical_speed=_JUMP_SPEED)
    previous = 0.
    for i, (elapsed, point) in enumerate(samples):
        world.pump(elapsed - previous)
        if interrupted() or play.pos_corrected != correction:
            return "jump_interrupted"
        world.move_fall(point, heading, round(elapsed * 1000), speed, landed=i == len(samples) - 1,
                        vertical_speed=_JUMP_SPEED)
        previous = elapsed
    world.move_stop()
    return None
