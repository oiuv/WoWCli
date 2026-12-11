"""Confirm a scripted in-instance vehicle trip after the normal NPC interaction."""

import math


BOARDING_WINDOW = 6.0
LANDING_WINDOW = 62.0  # The Vortex carrier has a 60-second realm fallback.
LANDING_RADIUS = 3.0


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
