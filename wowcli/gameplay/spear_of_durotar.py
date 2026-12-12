"""Cross to the Twilight Highlands on the Spear of Durotar."""

import math
import time

from navpath import nav
from wowcli.factions import FACTION_BY_RACE
from wowcli.gameplay import flight_route, mounts, transport_deck, transport_ride as rides
from wowcli.gameplay.vehicles import passenger_pose
from wowcli.session import emit_data
from wowcli.transport_data import DUROTAR_DECK, SPEAR_OF_DUROTAR


# Transport::Update sends passengers back to Kalimdor as it ENTERS node
# 119. Its nominal dwell is already on the return map. Give the rider
# time to mount, then fly clear on the gentle turn above Dragonmaw Port.
_APPROACH = 90
_RELEASE = 15
_MARGIN = 8
_EXIT = (-2., 14., -13.819)


def _stops(route):
    if route.display_id != 7546 or route.track is None or route.period_ms != 534100:
        return ()
    stops = tuple(d for d in route.docks if d.station)
    if tuple((d.node.index, d.node.map_id) for d in stops) != ((15, 1), (119, 0)):
        return ()
    return stops


def budget(route, selector):
    stops = _stops(route)
    if stops and selector == "0":
        return rides.TransportLeg(route, *stops).schedule_budget
    return rides.DEFAULT_TIMEOUT


def _clear(collision, offset, start, end):
    hull = transport_deck.model_ray(collision, 7546, 1.)
    for dx, dz in ((0., 0.1), (0., 1.6), (-0.75, 0.6), (0.75, 0.6)):
        a = (offset[0] + dx, offset[1], offset[2] + dz)
        b = (_EXIT[0] + dx, _EXIT[1], _EXIT[2] + dz)
        if hull(a, b) is not None:
            return False
    return (flight_route._clear_route(nav, 0, start, end) is None
            and flight_route.model_hit(collision, 0, start, end) is None)


def _wait(world, route, terminal, seconds_before_return, deadline):
    last_map = world.map_id
    while time.monotonic() < deadline:
        if world.play.is_dead() or world.play.vehicle:
            return "character_unavailable"
        if world.play.pending_worldport is None:
            if not rides._is_transport(world, route):
                return "passenger_unconfirmed"
            if world.map_id != last_map:
                last_map = world.map_id
                emit_data(world, "transport_ride_progress", {"entry": route.entry, "status": "cross_map_passenger",
                                                             "map_id": last_map})
                if last_map != terminal.node.map_id:
                    return "departure_window_missed"
            if world.map_id == terminal.node.map_id:
                phase, _ = rides._phase(world, route)
                if phase is not None:
                    remaining = (terminal.arrival_ms - phase) / 1000
                    if remaining < _MARGIN:
                        return "departure_window_missed"
                    if remaining <= seconds_before_return:
                        return None
        world.pump(min(0.25, max(0., deadline - time.monotonic())))
    return "timed_out"


def _depart(world, route, terminal, deadline):
    if world.map_id != terminal.node.map_id:
        return "not_in_highlands"
    if error := mounts.flight_blocker(world):
        return error
    if error := _wait(world, route, terminal, _RELEASE, deadline):
        return error
    if error := mounts.flight_blocker(world):
        return error
    if world.play.rooted or world._mguid() != world.char_guid:
        return "movement_locked"
    offset = world.transport_local[:3]
    if math.dist(offset, DUROTAR_DECK) > 0.3:
        return "deck_position_unconfirmed"
    try:
        collision = flight_route.model_data(nav)
        if not collision:
            return "collision_data_unavailable"
        # A first terrain query may have to load a tile. Never detach using a
        # position that the ship passed while the collision check was running.
        for _ in range(3):
            phase, _ = rides._phase(world, route)
            if phase is None or terminal.arrival_ms - phase < 1000 * _MARGIN:
                return "departure_window_missed"
            frame = route.track.pose(phase)
            start, heading = passenger_pose(*frame, world.transport_local)
            end, _ = passenger_pose(*frame, (*_EXIT, 0))
            if not _clear(collision, offset, start, end):
                return "departure_path_unavailable"
            updated, _ = rides._phase(world, route)
            if updated is not None and 0 <= updated - phase <= 50:
                break
        else:
            return "transport_unobserved"
    except (RuntimeError, *flight_route.COLLISION_ERRORS):
        return "collision_data_unavailable"
    flight = world.play.flight
    if deadline - time.monotonic() < math.dist(start, end) / flight.speed + 1:
        return "insufficient_time_for_voyage"
    world.pos, world.orientation = start, heading
    world.leave_transport_natural()
    flight._set_airborne(world, True)
    outcome = flight._advance(world, start, end, deadline - time.monotonic())
    return "airborne" if outcome == "arrived" else outcome


def visit(world, route, selector, deadline):
    stops = _stops(route)
    if not stops:
        return {"status": "transport_route_unavailable"}
    pier, sky = stops
    aboard = rides._is_transport(world, route)
    if world.on_transport and not aboard:
        return {"status": "passenger_unconfirmed"}
    if selector in ("1", "dock=15", "depart"):
        if not aboard:
            return {"status": "passenger_unconfirmed"}
        if selector == "depart":
            return {"status": _depart(world, route, sky, deadline)}
        gangway = rides.GANGWAYS[(SPEAR_OF_DUROTAR, pier.node.index)]
        return {"status": rides._step_off(world, route, pier, gangway, deadline), "arrival_node": pier.node.index}
    if selector not in ("board", "0"):
        return {"status": "destination_dock_unavailable"}
    if not aboard:
        if FACTION_BY_RACE.get(world.char_race) != "horde":
            return {"status": "wrong_faction", "required_faction": "horde"}
        if world.map_id != pier.node.map_id:
            return {"status": "departure_dock_unavailable"}
        target = None if selector == "board" else sky
        status = rides._board(world, route, pier, target, deadline)
        if status != "boarded":
            return {"status": status}
    if selector == "board":
        return {"status": "boarded"}
    if error := _wait(world, route, sky, _APPROACH, deadline):
        return {"status": error}
    phase, _ = rides._phase(world, route)
    return {"status": "approaching_highlands", "exit_method": "flying_mount",
            "exit_in_seconds": max(0, (sky.arrival_ms - phase) / 1000 - _RELEASE)}
