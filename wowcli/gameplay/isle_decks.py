"""Walk on the two stationary quest ships above the Isle of Thunder water mesh."""

import math

from wowcli.gameplay import flight_route, transport_deck
from wowcli.gameplay.vehicles import passenger_pose


MAP_ID = 1064
_SEABOLT = 215423
_SHIPS = {_SEABOLT: 12843, 200004: 9008}
# Model-local ends of the Seabolt staircase. Sample the actual floor along it.
_STAIRS = ((13.4, -5.6, 5.03), (20.5, -5.6, 9.63))


def _trace(hit, start, goal, via=()):
    points = []
    for target in (*via, goal):
        if math.dist(start, target) < 0.1:
            continue
        section = transport_deck.supported_path(hit, start, target)
        # Interaction points can sit just above or below the deck.
        if not section or math.dist(section[-1], target) > 1.3:
            return None
        points.extend(section)
        start = points[-1]
    return points or [start]


def _route(ship, collision, start, goal):
    origin, yaw = ship.position(), ship.o
    display = _SHIPS[ship.entry]

    def hit(a, b):
        return collision.object_surface_hit(display, origin, yaw, 1.0, a, b)

    points = _trace(hit, start, goal)
    if points or ship.entry != _SEABOLT:
        return points
    stairs = [passenger_pose(origin, yaw, (*offset, 0))[0] for offset in _STAIRS]
    if start[2] > goal[2]:
        stairs.reverse()
    return _trace(hit, start, goal, stairs)


def path(play, terrain, start, goal, lift):
    """Return None off the ships. Never substitute the water mesh for a missing deck."""
    for entry in _SHIPS:
        ship = play.nearest(entry, ("go",))
        if ship is None:
            continue
        origin = ship.position()
        if not all(3 < point[2] - origin[2] < 14 and math.dist(point, origin) <= 45 for point in (start, goal)):
            continue
        try:
            collision = flight_route.model_data(terrain)
            points = _route(ship, collision, start, goal) if collision else None
        except flight_route.COLLISION_ERRORS:
            points = None
        if not points:
            return None, "deck_unreachable"
        return [(x, y, z + lift) for x, y, z in points], "ok"
    return None
