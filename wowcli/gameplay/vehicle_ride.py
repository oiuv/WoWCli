"""Confirm a scripted in-instance vehicle trip after the normal NPC interaction."""

import math
import time

from wowcli.gameplay.knockback import GRAVITY


BOARDING_WINDOW = 6.0
LANDING_WINDOW = 62.0  # The Vortex carrier has a 60-second realm fallback.
LANDING_RADIUS = 3.0


def scenario_unavailable(world, map_id):
    play = world.play
    if world.map_id != map_id:
        return "outside_scenario"
    if world.pos is None or play.pending_worldport is not None or not play.me() or play.is_dead():
        return "character_unavailable"
    return None


def movement_busy(world):
    play = world.play
    return (play.vehicle or play.on_taxi() or world.on_transport or play.flight.airborne
            or play.rooted or play.own_spline is not None or world._mguid() != world.char_guid)


def descend_to_surface(world, map_id, floor, *, deadline=None):
    """Finish a short vertical drop onto a known surface after a passenger exit."""
    start = world.pos
    correction = world.play.pos_corrected
    duration = math.sqrt(2 * (start[2] - floor[2]) / GRAVITY)
    # Do not start a descent we cannot finish within the caller's budget.
    if deadline is not None and time.monotonic() + duration + .5 > deadline:
        return "landing_unconfirmed"
    elapsed = 0.
    while elapsed < duration:
        point = (*start[:2], start[2] - 0.5 * GRAVITY * elapsed ** 2)
        world.move_fall(point, world.orientation, round(elapsed * 1000), 0.)
        tick = min(0.125, duration - elapsed)
        world.pump(tick)
        elapsed += tick
        if (world.map_id != map_id or world.play.pos_corrected != correction or world.play.is_dead()
                or world.on_transport or world.play.vehicle):
            return "landing_interrupted"
    world.move_fall(floor, world.orientation, round(duration * 1000), 0., landed=True)
    world.pump(0.5)
    if world.map_id != map_id or math.dist(world.pos, floor) > 1. or world.play.is_dead() or world.play.vehicle:
        return "landing_unconfirmed"
    return "arrived"


def wait_for_landing(world, portal, source_guid, remaining):
    play = world.play

    def interruption():
        if play.is_dead():
            return "character_unavailable"
        if world.map_id != portal.source_map or play.pending_worldport is not None:
            return "unexpected_arrival"
        return None

    def carrier():
        guid = play.vehicle_guid
        if not play.vehicle or play.vehicle_seat is None:
            return None
        entry = portal.ride_carrier_entry
        if entry == portal.entry:
            return guid if guid == source_guid else None
        if guid == source_guid:
            return None
        unit = play.objs.get(guid)
        return guid if unit is not None and unit.entry == (entry or portal.entry) else None

    play._wait(lambda: interruption() or carrier(), min(BOARDING_WINDOW, remaining()))
    if error := interruption():
        return {"status": error}
    guid = carrier()
    if guid is None:
        return {"status": "boarding_unconfirmed" if remaining() else "timed_out"}

    def landed():
        return (not play.vehicle and play.own_spline is None
                and math.dist(world.pos, portal.destination) <= LANDING_RADIUS)

    play._wait(lambda: interruption() or landed(), min(LANDING_WINDOW, remaining()))
    result = {"vehicle_guid": str(guid)}
    if error := interruption():
        return dict(result, status=error)
    if landed():
        return dict(result, status="arrived", arrival={"kind": "vehicle_landing", "map_id": world.map_id,
                                                      "position": world.pos})
    return dict(result, status="landing_unconfirmed" if remaining() else "timed_out")
