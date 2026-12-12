"""Walk onto scheduled transports, ride as a passenger and leave at a dock."""

from contextlib import nullcontext
from dataclasses import dataclass
import math
import struct
import time

from navpath import nav
from wowcli.gameplay import quest_transport, swimming, transports
from wowcli.session import emit_data
from wowcli.transport_data import (
    HORDE_SUBMARINE, HORDE_SUBMARINE_STOPS, AIRSHIPS, LOCAL_TRANSPORT_MODELS,
    DUROTAR_DECK, DUROTAR_PIER, SISTER_MERCY, SPEAR_OF_DUROTAR, STOLEN_ZEPPELIN,
    UNDERCITY_GATES, WESTGUARD_PIER, Dock, Route,
    world_point as _world_point,
)


DEFAULT_TIMEOUT = 600.0
BOARDING_ALLOWANCE = 30.0
DOCK_MARGIN = 2.0
WALK_SPEED = 3.5
HEARTBEAT = 0.25


@dataclass(frozen=True)
class Gangway:
    # The first point is on the pier. The other points follow the walkable
    # ramp from its outer edge to a place on the main deck.
    pier: tuple[float, float, float]
    deck: tuple[tuple[float, float, float], ...]
    swim: bool = False


ICEBREAKER_DECK = (
    (6, 13.5, 5.20), (6, 12.65, 5.24), (6, 10, 6.80),
    (6, 7, 8.56), (6, 4, 9.61),
)
VENGEANCE_DECK = ((-2, -15.98, -17.68), (-2, -8, -17.67))

# Both ramps meet at the same point on the main deck. The ship docks on
# opposite sides in Menethil and Valgarde.
NORTHSPEAR_DECK = (
    (6, 13.5, 5.24), (6, 12.65, 5.28), (6, 10, 6.87),
    (6, 7, 8.64), (6, 5, 9.64), (6, 0, 9.68),
)


SMALL_SHIP_DECK = ((-3, 12.8, 5.86), (-3, 11, 6.08), (-3, 10, 6.10), (-3, 0, 6.10))
GROMGOL_DECK = ((-6, -15.9, -17.72), (-6, -12, -17.72), (-6, -7, -17.67))
ZEPPELIN_CENTER_DECK = ((-6, 0.15, -17.76), (-6, -0.9, -17.67))


# These docks use opposite sides. Both approaches meet past the cabin wall.
TWILIGHT_DECK = (-9, -7.5, -17.348)
DRAGONMAW_GANGWAY = Gangway(
    (-6, -17.2, -17.63),
    ((-6, -15.9, -17.72), (-6, -12, -17.664), (-8.75, -10, -17.414), (-9, -9.75, -17.348), TWILIGHT_DECK),
)
KRAZZWORKS_GANGWAY = Gangway(
    (-6, 1.65, -16.78),
    ((-6, 0.15, -17.76), (-6, -1, -17.673), (-9, -6, -17.349), TWILIGHT_DECK),
)
TUSKARR_DECK = ((0, 18.9, 4.755), (0, 17.5, 5.672), (0, 16, 6.653))
NIGHT_ELF_SHIP_DECK = ((1, 10.5, 4.925), (1, 10, 5.133), (1, 9.5, 5.34), (1, 9, 4.9), (1, 6, 4.9))


VASHJIR_DECK = ((2, 13, 5.536), (2, 10, 5.015), (2, 6, 5.11))


SUBWAY_DECK = ((0, -4.15, -10.468), (0, -3.2, -10.468))
UNDERCITY_LOWER = Gangway((-11.4, 0, -0.5265), ((-6.9, 0, -0.464), (0, 0, -0.464)))
UNDERCITY_UPPER = Gangway((11.4, 0, -0.2279), ((6.9, 0, -0.464), (0, 0, -0.464)))


# Candidate paths measured on the 18414 world and the matching collision model.
GANGWAYS = {
    (SPEAR_OF_DUROTAR, 15): Gangway(DUROTAR_PIER, ((-2., 0.1, -17.838), DUROTAR_DECK)),
    (20808, 6): Gangway((-3, -14.25, 5.865),
                        ((-3, -12.8, 5.83), (-3, -11, 6.02), (-3, -9.5, 6.10), (-3, 0, 6.10))),
    (20808, 16): Gangway((-3, 14.25, 6.677), SMALL_SHIP_DECK),
    (176231, 5): Gangway((-3, 14.25, 5.782), SMALL_SHIP_DECK),
    (176231, 14): Gangway((-3, -14.25, 4.969),
                         tuple((x, -y, z) for x, y, z in SMALL_SHIP_DECK)),
    (176310, 5): Gangway((-3, 14.4, 5.75), SMALL_SHIP_DECK),
    (176310, 16): Gangway((-3, 14.4, 6.96), SMALL_SHIP_DECK),
    (STOLEN_ZEPPELIN, 1): Gangway(WESTGUARD_PIER, ZEPPELIN_CENTER_DECK),
    (STOLEN_ZEPPELIN, 24): Gangway(WESTGUARD_PIER, ZEPPELIN_CENTER_DECK),
    (164871, 4): Gangway((-6, 1.5, -17.307), ZEPPELIN_CENTER_DECK),
    (164871, 19): Gangway((-6, 1.5, -17.837), ZEPPELIN_CENTER_DECK),
    (175080, 3): Gangway((-6, -17.1, -17.61), GROMGOL_DECK),
    (175080, 12): Gangway((-6, -17.1, -17.38), GROMGOL_DECK),
    (176495, 3): Gangway((-6, 1.5, -17.65), ZEPPELIN_CENTER_DECK),
    (176495, 19): Gangway((-6, 1.5, -17.71), ZEPPELIN_CENTER_DECK),
    (190549, 4): Gangway((-6, -17.2, -16.956), GROMGOL_DECK),
    (190549, 27): Gangway((-6, -17.2, -17.957), GROMGOL_DECK),
    (206329, 2): DRAGONMAW_GANGWAY,
    (206329, 13): KRAZZWORKS_GANGWAY,
    (206328, 2): KRAZZWORKS_GANGWAY,
    (206328, 8): DRAGONMAW_GANGWAY,
    (190536, 4): Gangway((6, 14.5, 5.453), ICEBREAKER_DECK),
    (190536, 16): Gangway((6, 14.5, 6.195), ICEBREAKER_DECK),
    (186238, 4): Gangway((-1, 1.65, -17.415), ((-1, 0.42, -17.75), (-1, -8, -17.72))),
    (186238, 20): Gangway((-1, -16.6, -17.196), ((-1, -15.98, -17.74), (-1, -8, -17.72))),
    (181689, 3): Gangway((-2, -17.45, -17.816), VENGEANCE_DECK),
    (181689, 10): Gangway((-2, -17.45, -17.172), VENGEANCE_DECK),
    (181688, 5): Gangway((6, -14.6, 5.11), tuple((x, -y, z) for x, y, z in NORTHSPEAR_DECK)),
    (181688, 36): Gangway((6, 14.6, 5.93), NORTHSPEAR_DECK),
    (181646, 6): Gangway((1, -11.5, 5.896), tuple((x, -y, z) for x, y, z in NIGHT_ELF_SHIP_DECK)),
    (181646, 17): Gangway((1, 11.5, 4.51), NIGHT_ELF_SHIP_DECK),
    (187568, 4): Gangway((0, 19.5, 4.812), TUSKARR_DECK),
    (187568, 18): Gangway((0, 19.5, 5.291), TUSKARR_DECK),
    (188511, 4): Gangway((0, 19.5, 4.854), TUSKARR_DECK),
    (188511, 24): Gangway((0, 19.5, 4.701), TUSKARR_DECK),
    (197195, 4): Gangway((2, 13.25, 5.032), VASHJIR_DECK),
    (203466, 12): Gangway((2, 13.75, 5.101), VASHJIR_DECK),
    (203620, 2): Gangway((-1, 16.5, 25.95), ((-1, 14, 25.95),), swim=True),
    (203620, 17): Gangway((-1, 15, 25.725), ((-1, 14, 25.95),)),
    (218204, 0): Gangway((0, -6.872, -10.946), SUBWAY_DECK),
    (218204, 1): Gangway((0, -7.022, -11.133), SUBWAY_DECK),
    (218205, 0): Gangway((0, -7.401, -11.111), SUBWAY_DECK),
    (218205, 1): Gangway((0, -7.401, -10.657), SUBWAY_DECK),
    **{(entry, 0): UNDERCITY_LOWER for entry in UNDERCITY_GATES},
    **{(entry, 1): UNDERCITY_UPPER for entry in UNDERCITY_GATES},
    (206608, 0): Gangway((6.6, 0, 2.061), ((5, 0, 0.396), (0, 0, 0.396))),
    (206608, 1): Gangway((6.4, 0, 0.532), ((5, 0, 0.396), (0, 0, 0.396))),
    (206609, 0): Gangway((4.525, -4.525, 0.653), ((3.535, -3.535, 0.396), (0, 0, 0.396))),
    (206609, 1): Gangway((4.525, -4.525, 0.575), ((3.535, -3.535, 0.396), (0, 0, 0.396))),
    (206610, 0): Gangway((0, -6.4, 0.542), ((0, -5, 0.396), (0, 0, 0.396))),
    (206610, 1): Gangway((0, -6.8, 0.814), ((0, -5, 0.396), (0, 0, 0.396))),
    (4170, 0): Gangway((0, 6, -0.058), ((0, 4, 0.04), (0, 0, 0.04))),
    (4170, 1): Gangway((6, 0, 0.459), ((4, 0, 0.04), (0, 0, 0.04))),
    (4171, 0): Gangway((-4.243, -4.243, 0.353), ((-2.828, -2.828, 0.04), (0, 0, 0.04))),
    (4171, 1): Gangway((0, -6, 0.353), ((0, -4, 0.04), (0, 0, 0.04))),
    (47296, 0): Gangway((-3, -5.196, 0.394), ((-2, -3.464, 0.04), (0, 0, 0.04))),
    (47296, 1): Gangway((6, 0, 0.648), ((4, 0, 0.04), (0, 0, 0.04))),
    (47297, 0): Gangway((0, 6, 0.407), ((0, 4, 0.04), (0, 0, 0.04))),
    (47297, 1): Gangway((6, 0, 0.652), ((4, 0, 0.04), (0, 0, 0.04))),
}


SHIP_MODELS = {
    STOLEN_ZEPPELIN: 3031,
    20808: 3015, 176231: 3015, 176310: 3015,
    164871: 3031, 175080: 3031, 176495: 3031, 190549: 3031, 190536: 7446,
    181646: 7087, 186238: 7546, 181689: 7546, 181688: 7446,
    187568: 7636, 188511: 7636, 197195: 9534, 203466: 9534, 203620: 9582, HORDE_SUBMARINE: 9583,
    206328: 3031, 206329: 3031,
    **LOCAL_TRANSPORT_MODELS,
}


def usable_docks(route):
    if SHIP_MODELS.get(route.entry) != route.display_id:
        return ()
    if route.entry == STOLEN_ZEPPELIN:
        # The outbound and inbound stops share a pier but have different headings.
        if (route.track is None or tuple(d.node.index for d in route.docks) != (1, 24)
                or not all(d.station and d.node.map_id == 571 for d in route.docks)):
            return ()
        return route.docks
    if route.entry == HORDE_SUBMARINE:
        stops = tuple(dock for dock in route.docks if dock.station and dock.node.map_id == 0
                      and dock.node.index in HORDE_SUBMARINE_STOPS)
        return stops if {d.node.index for d in stops} == HORDE_SUBMARINE_STOPS.keys() else ()
    return tuple(dock for dock in route.docks if (route.entry, dock.node.index) in GANGWAYS)


@dataclass(frozen=True)
class TransportLeg:
    route: Route
    origin: Dock
    target: Dock

    @property
    def key(self):
        return "transport", self.route.spawn_id, self.origin.node.index, self.target.node.index

    @property
    def name(self):
        return self.route.name

    @property
    def source_map(self):
        return self.origin.node.map_id

    @property
    def target_map(self):
        return self.target.node.map_id

    @property
    def entrance(self):
        return _world_point(self.origin, GANGWAYS[(self.route.entry, self.origin.node.index)].pier)

    @property
    def destination(self):
        return _world_point(self.target, GANGWAYS[(self.route.entry, self.target.node.index)].pier)

    @property
    def sailing_seconds(self):
        return ((self.target.arrival_ms - self.origin.departure_ms) % self.route.period_ms) / 1000

    @property
    def estimated_seconds(self):
        return self.route.period_ms / 2000 + self.sailing_seconds

    @property
    def schedule_budget(self):
        return math.ceil(self.route.period_ms / 1000 + self.sailing_seconds + BOARDING_ALLOWANCE)


def available_routes(catalog):
    try:
        return catalog.transport_routes
    except (OSError, ValueError, KeyError, TypeError, struct.error):
        return ()


def ride_legs(routes):
    for route in routes:
        # Neither the swimming crossings nor a loop at one pier is an overland link.
        if route.entry in (HORDE_SUBMARINE, STOLEN_ZEPPELIN):
            continue
        docks = usable_docks(route)
        if any(GANGWAYS[(route.entry, dock.node.index)].swim for dock in docks):
            continue
        for origin in docks:
            for target in docks:
                if target != origin:
                    yield TransportLeg(route, origin, target)


def cross_map_legs(routes):
    return (leg for leg in ride_legs(routes) if leg.source_map != leg.target_map)


def _target_docks(docks, selector):
    if selector.startswith("dock="):
        index = int(selector.removeprefix("dock="))
        return tuple(dock for dock in docks if dock.node.index == index)
    map_id = int(selector)
    return tuple(dock for dock in docks if dock.node.map_id == map_id)


def _quest_leg(route, selector):
    voyage = quest_transport.VOYAGES.get(int(selector.removeprefix("quest=")))
    if voyage is None or voyage.entry != route.entry:
        return None, None
    origin = next((dock for dock in usable_docks(route) if dock.node.index == voyage.departure_node), None)
    sea = next((dock for dock in route.docks if dock.node.index == voyage.sea_node), None)
    return voyage, TransportLeg(route, origin, sea) if origin is not None and sea is not None else None


def _valid_selector(selector):
    return selector in {"board", "depart"} or any(
        selector.removeprefix(prefix).isdecimal() for prefix in ("dock=", "quest=", "npc="))


def script_budget(catalog, entry, selector):
    """Reserve enough time for the longest possible sailing to the selected dock."""
    if not entry.isdecimal() or not _valid_selector(selector):
        return 0
    entry = int(entry)
    if entry == SPEAR_OF_DUROTAR:
        from wowcli.gameplay import spear_of_durotar
        route = next((r for r in available_routes(catalog) if r.entry == entry), None)
        return spear_of_durotar.budget(route, selector) if route else 0
    if selector == "board":
        return DEFAULT_TIMEOUT if entry == STOLEN_ZEPPELIN or entry in AIRSHIPS else 0
    if selector == "depart":
        return DEFAULT_TIMEOUT if entry in AIRSHIPS else 0
    if selector.startswith("npc="):
        return DEFAULT_TIMEOUT if entry in AIRSHIPS or entry == SISTER_MERCY else 0
    if selector.startswith("quest="):
        route = next((route for route in available_routes(catalog) if route.entry == entry), None)
        if route is None:
            return 0
        _, leg = _quest_leg(route, selector)
        return leg.schedule_budget + quest_transport.RESCUE_ALLOWANCE if leg is not None else 0
    budgets = []
    for route in available_routes(catalog):
        if route.entry == entry:
            docks = usable_docks(route)
            budgets.extend(TransportLeg(route, origin, target).schedule_budget
                           for target in _target_docks(docks, selector) for origin in docks if origin != target)
    return max(budgets, default=0)


def _local_point(dock, position):
    ax, ay, az = dock.node.position
    x, y, z = (component - anchor for component, anchor in zip(position, (ax, ay, az)))
    cos, sin = math.cos(dock.orientation), math.sin(dock.orientation)
    return x * cos + y * sin, -x * sin + y * cos, z


def _is_transport(world, route):
    guid = world.transport_guid
    if not world.on_transport or guid is None or not transports.is_world_transport(guid) or world.transport_local is None:
        return False
    if route.local:
        obj = world.play.objs.get(guid)
        return obj is not None and transports.matches(route, obj)
    return (guid & 0xFFFFFFFF) == route.spawn_id


def observe_self(world, movement):
    """Adopt the passenger attached to our character by a server create block."""
    guid = movement.get("transport", 0)
    if transports.is_world_transport(guid) and "transport_local" in movement:
        world.on_transport = True
        world.transport_guid = guid
        world.transport_local = movement["transport_local"]
        world.transport_seat = movement["transport_seat"]
    elif transports.is_world_transport(getattr(world, "transport_guid", None) or 0):
        world.on_transport = False
        world.transport_guid = None
        world.transport_local = None


def _phase(world, route):
    sample = transports._observation(world, route, time.monotonic())
    return sample.get("estimated_progress_ms"), sample.get("guid")


def _short_stop(route, dock):
    return route.local and dock.dwell_ms < 8000


def _gangway_speed(play, route, dock, gangway):
    if gangway.swim:
        return play.swim_speed()
    return min(7.0 if _short_stop(route, dock) else WALK_SPEED, play.run_speed())


def _boarding_seconds(route, dock, speed):
    gangway = GANGWAYS[(route.entry, dock.node.index)]
    path = (gangway.pier, *gangway.deck)
    walking = sum(math.dist(start, end) for start, end in zip(path, path[1:]))
    return walking / speed + (0.5 if _short_stop(route, dock) else 5)


def observed_ride_seconds(leg, phase_ms, ready_seconds, run_speed):
    """Estimate time from reaching the pier to reaching the destination."""
    speed = min(7.0 if _short_stop(leg.route, leg.origin) else WALK_SPEED, run_speed)
    if speed <= 0:
        return leg.estimated_seconds
    period = leg.route.period_ms
    progress = phase_ms + int(ready_seconds * 1000)
    departure = ((leg.origin.departure_ms - progress) % period) / 1000
    if departure <= _boarding_seconds(leg.route, leg.origin, speed):
        departure += period / 1000
    return departure + leg.sailing_seconds


def _docked(world, route, dock, minimum=0.0):
    if world.map_id != dock.node.map_id or world.play.pending_worldport is not None:
        return None
    phase, guid = _phase(world, route)
    if phase is None:
        return None
    remaining = dock.remaining_ms(phase, route.period_ms)
    margin = 250 if _short_stop(route, dock) else DOCK_MARGIN * 1000
    if minimum * 1000 < remaining <= dock.dwell_ms - margin:
        return int(guid)
    return None


def _walk_segments(world, dock, points, speed, allowed, swap=None, *, swim=False):
    """Use ordinary start, heartbeat and stop movement over a measured gangway."""
    with swimming.movement_mode(world) if swim else nullcontext():
        return _move_segments(world, dock, points, speed, allowed, swap, swim)


def _move_segments(world, dock, points, speed, allowed, swap, swim):
    for index, destination in enumerate(points):
        if not allowed():
            return False
        start = world.pos
        distance = math.dist(start, destination)
        if distance > 0.02:
            dx, dy, dz = (b - a for a, b in zip(start, destination))
            heading = math.atan2(dy, dx) % math.tau
            movement = {"pitch": math.atan2(dz, math.hypot(dx, dy))} if swim else {}
            count = math.ceil(distance / (speed * HEARTBEAT))
            duration = distance / speed
            world.move_forward(start, heading, start=True, **movement)
            for step in range(1, count + 1):
                world.pump(duration / count)
                if not allowed():
                    return False
                fraction = step / count
                point = tuple(a + (b - a) * fraction for a, b in zip(start, destination))
                if world.on_transport:
                    world.transport_local = (*_local_point(dock, point), (heading - dock.orientation) % math.tau)
                world.move_forward(point, heading, **movement)
            world.move_stop()
        if swap is not None and swap[0] == index:
            swap[1]()
    return True


def _report(world, route, status, **details):
    data = {"status": status, "entry": route.entry, "spawn_id": route.spawn_id,
            "map_id": world.map_id, "position": world.pos, **transports.passenger_fields(world), **details}
    emit_data(world, "transport_ride_result", data)


def _step_off(world, route, dock, gangway, deadline):
    short = _short_stop(route, dock)
    speed = _gangway_speed(world.play, route, dock, gangway)
    if speed <= 0:
        return "movement_locked"
    deck = tuple(_world_point(dock, point) for point in reversed(gangway.deck))
    pier = _world_point(dock, gangway.pier)
    while time.monotonic() < deadline and _is_transport(world, route):
        if world.play.is_dead():
            return "character_unavailable"
        position = _world_point(dock, world.transport_local[:3])
        minimum = 15
        if route.local or dock.dwell_ms <= (minimum + DOCK_MARGIN) * 1000:
            points = (position, *deck, pier)
            minimum = sum(math.dist(start, end) for start, end in zip(points, points[1:])) / speed
            minimum += 0.5 if short else 3
        if not world.play.rooted and _docked(world, route, dock, minimum=minimum):
            emit_data(world, "transport_ride_progress", {
                "entry": route.entry, "status": "at_destination_dock", "map_id": world.map_id, "node": dock.node.index,
            })
            world.pos = position
            def allowed():
                return (time.monotonic() < deadline and not world.play.is_dead() and not world.play.rooted
                        and _docked(world, route, dock) is not None)
            detach = (len(deck), world.leave_transport_natural)
            moved = _walk_segments(world, dock, (*deck, pier), speed, allowed, detach, swim=gangway.swim)
            return "arrived" if moved else "swim_interrupted" if gangway.swim else "walk_interrupted"
        world.pump(0.2 if short else 0.5)
    return "destination_dock_unconfirmed"


def _board(world, route, origin, target, deadline, arrival_allowance=12):
    play = world.play
    departure = GANGWAYS[(route.entry, origin.node.index)]
    pier = _world_point(origin, departure.pier)
    short = _short_stop(route, origin)
    deck = tuple(_world_point(origin, point) for point in departure.deck)
    remaining = lambda: max(0.0, deadline - time.monotonic())

    def unavailable():
        return play.is_dead() or play.on_taxi() or play.vehicle or play.pending_worldport is not None or not remaining()

    if play.rooted:
        emit_data(world, "transport_ride_progress", {"entry": route.entry, "status": "waiting_for_movement",
                                                    "map_id": world.map_id})
        if not play._wait(lambda: not play.rooted or unavailable(), remaining()) or unavailable():
            return "movement_locked"

    if departure.swim:
        approached = swimming.move_to(world, pier, deadline, nav)
        if approached != "arrived":
            return approached
    else:
        outcome = play.walk_to(lambda: pier, 0.2, "transport-take", [], timeout=remaining(), fail="return",
                               abort_fn=unavailable, require_path=True)
        if outcome != "ok":
            return "movement_locked" if outcome == "stuck" and play.rooted else "pier_unreachable"
    if math.dist(world.pos, pier) > 0.55:
        return "pier_unreachable"

    speed = _gangway_speed(play, route, origin, departure)
    if speed <= 0:
        return "movement_locked"
    minimum = _boarding_seconds(route, origin, speed)
    emit_data(world, "transport_ride_progress", {"entry": route.entry, "status": "waiting_at_pier", "map_id": world.map_id})
    while not unavailable():
        guid = _docked(world, route, origin, minimum=minimum)
        if guid is not None:
            to_arrival = 0
            if target is not None:
                phase, _ = _phase(world, route)
                to_arrival = ((target.arrival_ms - phase) % route.period_ms) / 1000
            if remaining() < to_arrival + arrival_allowance:
                return "insufficient_time_for_voyage"

            def allowed():
                return not unavailable() and not play.rooted and _docked(world, route, origin) == guid

            def attach():
                x, y, z = _local_point(origin, world.pos)
                world.board_natural(guid, x, y, z)

            if not _walk_segments(world, origin, deck, speed, allowed, (0, attach), swim=departure.swim):
                return "swim_interrupted" if departure.swim else "walk_interrupted"
            break
        world.pump(0.2 if short else 0.5)
    else:
        return "departure_dock_unconfirmed"

    emit_data(world, "transport_ride_progress", {"entry": route.entry, "status": "on_deck", "map_id": world.map_id})
    return "boarded"


def ride(world, route, origin, target, deadline):
    """Run a route with known gangways. Stop on a valid deck if arrival times out."""
    status = _board(world, route, origin, target, deadline)
    if status != "boarded":
        return status
    play = world.play
    arrival = GANGWAYS[(route.entry, target.node.index)]
    if origin.node.map_id == target.node.map_id:
        return _step_off(world, route, target, arrival, deadline)
    while time.monotonic() < deadline and not play.is_dead():
        if world.map_id == target.node.map_id and play.pending_worldport is None:
            if not _is_transport(world, route):
                return "passenger_unconfirmed"
            emit_data(world, "transport_ride_progress", {"entry": route.entry, "status": "cross_map_passenger",
                                                        "map_id": world.map_id})
            return _step_off(world, route, target, arrival, deadline)
        world.pump(0.5)
    return "worldport_unconfirmed"


def _take_quest_voyage(world, route, selector, timeout):
    voyage, leg = _quest_leg(route, selector)
    if voyage is None:
        _report(world, route, "unsupported_transport_quest", quest_id=int(selector.removeprefix("quest=")))
        return
    play = world.play
    if leg is None:
        _report(world, route, "departure_dock_unavailable", quest_id=voyage.quest)
        return
    if timeout is None:
        timeout = max(DEFAULT_TIMEOUT, leg.schedule_budget + quest_transport.RESCUE_ALLOWANCE)
    deadline = time.monotonic() + timeout
    can_depart = _is_transport(world, route) if world.on_transport else world.map_id == leg.source_map
    if play.quest_status(voyage.quest) != "incomplete":
        status = "quest_not_in_progress"
    elif not can_depart:
        status = "departure_dock_unavailable"
    else:
        status = "boarded" if world.on_transport else _board(
            world, route, leg.origin, leg.target, deadline, arrival_allowance=quest_transport.RESCUE_ALLOWANCE)
        if status == "boarded":
            status = quest_transport.wait_for_rescue(world, voyage, deadline)
    _report(world, route, status, quest_id=voyage.quest, quest_status=play.quest_status(voyage.quest),
            departure_node=voyage.departure_node, sea_node=voyage.sea_node, timeout_seconds=timeout)


def execute(world, args):
    positional = list(args)
    timeout = None
    if positional and positional[-1].startswith("timeout="):
        timeout = float(positional.pop().partition("=")[2])
    if (len(positional) != 2 or not positional[0].isdecimal()
            or not _valid_selector(positional[1])
            or timeout is not None and (not math.isfinite(timeout) or timeout <= 0)):
        raise ValueError("usage: transport-take ENTRY MAP_ID|dock=NODE|quest=ID|npc=ENTRY|board|depart [timeout=SECONDS]")
    entry, selector = int(positional[0]), positional[1]
    route = next((route for route in available_routes(world.client_catalog) if route.entry == entry), None)
    if route is None:
        emit_data(world, "transport_ride_result", {"status": "transport_route_unavailable", "entry": entry})
        return
    play = world.play
    if world.pos is None or play.pending_worldport is not None or play.is_dead() or play.on_taxi() or play.vehicle:
        _report(world, route, "character_unavailable")
        return
    if entry in AIRSHIPS and (selector in ("board", "depart") or selector.startswith("npc=")):
        from wowcli.gameplay import airships
        seconds = DEFAULT_TIMEOUT if timeout is None else timeout
        result = airships.visit(world, route, selector, time.monotonic() + seconds)
        _report(world, route, timeout_seconds=seconds, **result)
        return
    if route.patrol_map is not None:
        _report(world, route, "no_scheduled_docks")
        return
    if selector.startswith("quest="):
        _take_quest_voyage(world, route, selector, timeout)
        return
    if entry == SPEAR_OF_DUROTAR:
        from wowcli.gameplay import spear_of_durotar
        seconds = spear_of_durotar.budget(route, selector) if timeout is None else timeout
        result = spear_of_durotar.visit(world, route, selector, time.monotonic() + seconds)
        _report(world, route, timeout_seconds=seconds, **result)
        return
    if selector == "board":
        docks = usable_docks(route) if entry == STOLEN_ZEPPELIN else ()
        seconds = DEFAULT_TIMEOUT if timeout is None else timeout
        if not docks:
            status = "departure_dock_unavailable"
        elif _is_transport(world, route):
            status = "boarded"
        elif world.on_transport or world.map_id != docks[0].node.map_id:
            status = "departure_dock_unavailable"
        else:
            status = _board(world, route, docks[0], None, time.monotonic() + seconds, arrival_allowance=3)
        _report(world, route, status, timeout_seconds=seconds)
        return
    if selector == "depart":
        _report(world, route, "departure_dock_unavailable")
        return
    if entry == SISTER_MERCY:
        from wowcli.gameplay import sister_mercy
        seconds = DEFAULT_TIMEOUT if timeout is None else timeout
        result = sister_mercy.visit(world, route, selector, time.monotonic() + seconds)
        _report(world, route, timeout_seconds=seconds, **result)
        return
    if selector.startswith("npc="):
        _report(world, route, "npc_route_unavailable", npc_entry=int(selector[4:]))
        return
    docks = usable_docks(route)
    origins = targets = docks
    if entry == STOLEN_ZEPPELIN:
        origins, targets = docks[:1], docks[1:]
    targets = _target_docks(targets, selector)
    if not targets:
        _report(world, route, "destination_dock_unavailable", destination=selector)
        return
    if len(targets) > 1:
        _report(world, route, "ambiguous_destination_dock", target_map_id=int(selector),
                dock_nodes=[dock.node.index for dock in targets])
        return
    target = targets[0]
    aboard = _is_transport(world, route)
    candidates = (dock for dock in origins if dock.node.map_id == world.map_id and not aboard)
    origin = min(candidates, key=lambda dock: math.dist(world.pos, dock.node.position), default=None)
    if timeout is None:
        timeout = DEFAULT_TIMEOUT
        if aboard:
            timeout = max(timeout, math.ceil(route.period_ms / 1000 + BOARDING_ALLOWANCE))
        elif origin is not None and origin != target:
            timeout = max(timeout, TransportLeg(route, origin, target).schedule_budget)
    deadline = time.monotonic() + timeout
    if not aboard and (origin is None or origin == target or world.on_transport):
        status = "departure_dock_unavailable"
    elif entry == HORDE_SUBMARINE:
        from wowcli.gameplay import horde_submarine
        status = horde_submarine.ride(world, route, origin, target, deadline)
    elif aboard:
        status = _step_off(world, route, target, GANGWAYS[(entry, target.node.index)], deadline)
    else:
        status = ride(world, route, origin, target, deadline)
    _report(world, route, status, target_map_id=target.node.map_id, arrival_node=target.node.index,
            departure_node=origin.node.index if origin else None, timeout_seconds=timeout)
