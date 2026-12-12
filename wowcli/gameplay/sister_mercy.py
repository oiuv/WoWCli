"""Walk between the island and Captain Ellis on the Sister Mercy."""

import math
import time

from navpath import nav
from wowcli.gameplay import flight_route, transport_deck as deck, transport_ride as rides
from wowcli.session import emit_data
from wowcli.transport_data import CAPTAIN_ELLIS, MERCY_ISLAND, MERCY_PIER, world_point


_SHIP = 7570
_STAIRS = 187117
_STAIR_MODEL = 7593
# Offsets relative to the docked ship. The island stairs and the moving
# gangway meet at a step between the second and third waypoints.
_BASE = (1.0, -23.0, 2.20)
_TOP = (0.0, -13.85, 7.66)
_BOARD = (0.0, -13.15, 8.48)
_DECK = (_BOARD, (0.0, -9.0, 8.73), (-2.4, -6.6, 8.727), (-2.4, -6.0, 9.625),
         (23.4, -4.8, 18.51), (33.0, -1.2, 20.915))
_RANGE = 3.0


def _paths(collision, stairs, dock, reverse):
    """Verify a supported corridor on both models before stepping off either one."""
    hull = deck.model_ray(collision, _SHIP, 1.0)

    def seam(a, b):
        stair = collision.object_surface_hit(_STAIR_MODEL, stairs.pos, stairs.o, 1.0,
                                             world_point(dock, a), world_point(dock, b))
        return min((depth for depth in (hull(a, b), stair) if depth is not None), default=None)

    waypoints = (_BASE, _TOP, *_DECK)
    if reverse:
        waypoints = waypoints[::-1]
    start, sections = waypoints[0], []
    for target in waypoints[1:]:
        on_stairs = min(start[1], target[1]) <= _TOP[1]
        points = deck.supported_path(seam if on_stairs else hull, start, target)
        if not points or math.dist(points[-1], target) > 0.15:
            return None
        sections.append(points)
        start = points[-1]
    return sections


def _captain(world):
    return deck.in_reach(world, world.play.objects_of(CAPTAIN_ELLIS, ("unit",)), _RANGE, lambda obj: obj.alive())


def _arrived(world):
    npc = _captain(world)
    if npc is None:
        return {"status": "onboard_npc_unavailable", "npc_entry": CAPTAIN_ELLIS}
    return {"status": "arrived", "npc_entry": CAPTAIN_ELLIS, "npc_guid": str(npc.guid),
            "transport_guid": str(world.transport_guid), "deck_position": world.transport_local[:3]}


def visit(world, route, selector, deadline):
    to_ship = selector == f"npc={CAPTAIN_ELLIS}"
    if not to_ship and selector != f"dock={MERCY_ISLAND}":
        return {"status": "npc_route_unavailable" if selector.startswith("npc=") else "destination_dock_unavailable"}
    dock = next((s for s in route.docks if s.node.index == MERCY_ISLAND and s.node.map_id == 571 and s.station), None)
    if dock is None or route.display_id != _SHIP or world.map_id != 571:
        return {"status": "departure_dock_unavailable"}
    play = world.play
    aboard = rides._is_transport(world, route)
    if world.on_transport and not aboard:
        return {"status": "character_unavailable"}
    if aboard and to_ship:
        return _arrived(world)
    if not to_ship and not aboard:
        return {"status": "not_aboard"}
    if aboard and math.dist(world.transport_local[:3], _DECK[-1]) > 0.6:
        return {"status": "deck_position_unconfirmed"}

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def unavailable():
        return (play.is_dead() or play.on_taxi() or play.vehicle or play.pending_worldport is not None
                or world.map_id != 571 or play.rooted or not remaining())

    speed = min(play.run_speed(), 3.5)
    if unavailable() or speed <= 0:
        return {"status": "movement_locked"}
    pier = world_point(dock, MERCY_PIER)
    if to_ship:
        outcome = play.walk_to(lambda: pier, 0.2, "transport-take", [], timeout=remaining(),
                               abort_fn=unavailable, fail="return", require_path=True)
        if outcome != "ok" or math.dist(world.pos, pier) > 0.55:
            return {"status": "pier_unreachable" if remaining() else "timed_out"}

    emit_data(world, "transport_ride_progress", {"entry": route.entry, "status": "waiting_for_dock",
                                                "node": MERCY_ISLAND, "map_id": 571})
    # Leave time for movement updates and lag along the 62-yard approach.
    minimum = 62.0 / speed + 6
    if minimum >= dock.dwell_ms / 1000 - rides.DOCK_MARGIN:
        return {"status": "insufficient_speed"}
    while not unavailable():
        guid = rides._docked(world, route, dock, minimum=minimum)
        if guid is not None:
            break
        world.pump(0.4)
    else:
        return {"status": "timed_out" if not remaining() else "character_unavailable"}
    if remaining() < minimum:
        return {"status": "insufficient_time_for_voyage"}
    stairs = play.nearest(_STAIRS, ("go",), pred=lambda obj: math.dist(obj.pos, pier) < 8.0)
    if stairs is None:
        return {"status": "stairway_unavailable"}
    try:
        collision = flight_route.model_data(nav)
        paths = _paths(collision, stairs, dock, not to_ship) if collision else None
    except flight_route.COLLISION_ERRORS:
        paths = None
    if not paths:
        return {"status": "deck_path_unavailable"}

    def allowed():
        return not unavailable() and rides._docked(world, route, dock) == guid

    def blocked():
        if not allowed() or not world.on_transport or world.transport_guid != guid:
            return "walk_interrupted"
        return None

    frame = lambda: (dock.node.position, dock.orientation)
    if to_ship:
        steps = tuple(world_point(dock, p) for p in (_BASE, _TOP, _BOARD))
        if not rides._walk_segments(world, dock, steps, speed, allowed):
            return {"status": "walk_interrupted"}
        world.board_natural(guid, *_BOARD)
        paths = paths[2:]
    else:
        world.pos = world_point(dock, world.transport_local[:3])
        paths = paths[:-2]

    for points in paths:
        if error := deck.walk(world, points, frame, blocked, speed_limit=speed):
            return {"status": error}
    if to_ship:
        play._wait(lambda: _captain(world) or unavailable(), min(3, remaining()))
        return _arrived(world)
    steps = tuple(world_point(dock, p) for p in (_TOP, _BASE, MERCY_PIER))
    if not rides._walk_segments(world, dock, steps, speed, allowed, (0, world.leave_transport_natural)):
        return {"status": "walk_interrupted"}
    return {"status": "arrived", "arrival_node": MERCY_ISLAND}
