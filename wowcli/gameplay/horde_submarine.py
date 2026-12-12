"""Walk, jump and swim between the Horde submarine and its two Vashj'ir stops."""

import math
import time

from navpath import nav
from wowcli.gameplay import flight_route, swimming, transport_deck, transport_ride as ride_ops
from wowcli.session import emit_data
from wowcli.transport_data import HORDE_SUBMARINE_STOPS


# Offsets in the docked submarine's frame. The cave has a dry gap, with no
# horizontal gangway. The upper ramp and the lower fin serve opposite trips.
_SHIP, _WATER = HORDE_SUBMARINE_STOPS[2]
_CAVE, _ = HORDE_SUBMARINE_STOPS[23]
_BOARD = (0, -15.50, 8.28)
_RAMP = (0, 15.87, 8.24)
_CAVE_LANDING = (1.42, 25.24, 1.29)
_CAVE_APPROACH = (1.30, 27.75, 1.90)
_LEDGE = (1.30, 25.37, 1.35)
_FIN = (-8.10, 20.20, -9.25)
_SPEED = 7.0
_JUMP_SPEED = 7.955547
_GRAVITY = 19.291105


def _progress(world, route, status, dock):
    emit_data(world, "transport_ride_progress", {"entry": route.entry, "status": status,
                                               "map_id": world.map_id, "node": dock.node.index})


def _surface(hit, point):
    x, y, z = point
    depth = hit((x, y, z + 0.25), (x, y, z - 0.25))
    return (x, y, z + 0.25 - depth) if depth is not None else None


def _cavern(collision, dock):
    def hit(a, b):
        start, end = ride_ops._world_point(dock, a), ride_ops._world_point(dock, b)
        contact = collision.first_hit(dock.node.map_id, start, end)
        return math.dist(start, contact.point) if contact else None
    return hit


def _ship_path(play, collision, dock, hull, start):
    models = []
    for entry, display in ((203398, 9563), (205062, 10399)):
        obj = next((item for item in play.objs.values()
                    if item.kind == "go" and item.entry == entry and item.pos
                    and math.dist(item.pos, dock.node.position) < 50), None)
        if obj is None:
            return None
        models.append((display, obj.pos, obj.o, 1.0))

    def hit(a, b):
        p, q = ride_ops._world_point(dock, a), ride_ops._world_point(dock, b)
        depths = [hull(a, b), *(collision.object_surface_hit(*model, p, q) for model in models)]
        return min((d for d in depths if d is not None), default=None)

    path = []
    if start[1] < _SHIP[1] or abs(start[0]) > 1.5:
        path = transport_deck.supported_path(hit, start, _SHIP)
        if path is None:
            return None
        start = path[-1] if path else start
    plank = transport_deck.supported_path(hit, start, _BOARD)
    if not plank or math.dist(plank[-1], _BOARD) > 0.1 or not _surface(hull, plank[-1]):
        return None
    return [*path, *plank]


def _arc(hull, cavern, start, destination, speed):
    """Solve a normal running jump and check the body corridor against both models."""
    if not start or not destination or start[2] <= destination[2]:
        return None
    dx, dy, drop = destination[0] - start[0], destination[1] - start[1], start[2] - destination[2]
    duration = (_JUMP_SPEED + math.sqrt(_JUMP_SPEED ** 2 + 2 * _GRAVITY * drop)) / _GRAVITY
    horizontal = math.hypot(dx, dy) / duration
    if horizontal > min(_SPEED, speed):
        return None
    previous = start
    steps = math.ceil(duration / 0.05)
    samples = []
    for step in range(1, steps + 1):
        t = duration * step / steps
        point = (start[0] + dx * step / steps, start[1] + dy * step / steps,
                 start[2] + _JUMP_SPEED * t - 0.5 * _GRAVITY * t * t)
        for height in (0.04, 0.85, 1.65):
            a = (*previous[:2], previous[2] + height)
            b = (*point[:2], point[2] + height)
            if hull(a, b) is not None or cavern(a, b) is not None:
                return None
        if step % 2 == 0 or step == steps:
            samples.append((t, point))
        previous = point
    return math.atan2(dy, dx), horizontal, samples


def _jump(world, dock, arc, guid, changed):
    direction, speed, samples = arc
    heading = (dock.orientation + direction) % math.tau
    leaving = world.on_transport
    if leaving:
        world.transport_local = (*world.transport_local[:3], direction % math.tau)
    world.play.posture.stand_for_movement(world)
    world.move_fall(world.pos, heading, 0, speed, jump=True, vertical_speed=_JUMP_SPEED)
    previous = 0.0
    for i, (elapsed, point) in enumerate(samples):
        world.pump(elapsed - previous)
        if changed():
            return "jump_interrupted"
        if leaving and i == 0:
            # The first airborne step is beyond the upper ramp. A stop here
            # would incorrectly end the fall on the moving transport.
            ride_ops.observe_self(world, {})
        position = ride_ops._world_point(dock, point)
        world.move_fall(position, heading, round(elapsed * 1000), speed,
                        landed=i == len(samples) - 1, vertical_speed=_JUMP_SPEED)
        previous = elapsed
    if leaving:
        world.move_stop()
    else:
        world.board_natural(guid, *point)
    world.pump(0.4)
    if changed() or world.on_transport == leaving or math.dist(position, world.pos) > 0.5:
        return "landing_unconfirmed"
    return None


def _water_exit(world, collision, hull, dock, deadline):
    offset = world.transport_local[:3]
    if math.dist(offset, _FIN) > 0.25:
        return "boarding_position_unconfirmed"
    target = ride_ops._world_point(dock, _WATER)
    for height in (0.06, 0.85, 1.65):
        if hull((*offset[:2], offset[2] + height), (*_WATER[:2], _WATER[2] + height)) is not None:
            return "model_blocks_path"
    status = swimming.path_status(nav.default_data_dir(), collision, world.map_id, world.pos, target)
    if status != "ready":
        return status
    if world.play.swim_speed() <= 0:
        return "movement_locked"
    # The fin is already under water at this stop.
    with swimming.movement_mode(world):
        world.leave_transport_natural()
    return swimming._swim(world, target, deadline)


class _Voyage:
    def __init__(self, world, route, target, deadline, collision):
        self.world = world
        self.route = route
        self.target = target
        self.deadline = deadline
        self.collision = collision
        self.correction = world.play.pos_corrected
        self.to_cave = target.node.index == 23
        deep = next(d for d in route.docks if d.node.index == 23)
        self.hull = transport_deck.model_ray(collision, route.display_id, 1.0)
        self.cavern = _cavern(collision, deep)

    def changed(self):
        play = self.world.play
        return (self.world.map_id != 0 or play.pending_worldport is not None or play.pos_corrected != self.correction
                or play.vehicle or play.on_taxi() or play.is_dead() or play.flight.airborne)

    def ready(self):
        return not self.changed() and not self.world.play.rooted and time.monotonic() < self.deadline

    def walk(self, dock, points, guid=None):
        def allowed():
            return (self.ready() and not self.world.on_transport and self.world.play.run_speed() >= ride_ops.WALK_SPEED
                    and (guid is None or ride_ops._docked(self.world, self.route, dock) == guid))
        destinations = [ride_ops._world_point(dock, p) for p in points]
        return ride_ops._walk_segments(self.world, dock, destinations, ride_ops.WALK_SPEED, allowed)

    def wait_at_pier(self, origin, steps):
        world = self.world
        start = ride_ops._local_point(origin, world.pos)
        walking = sum(math.dist(a, b) for a, b in zip((start, *steps), steps))
        # Include the full upper ramp walk or the shorter jump onto the fin.
        minimum = walking / ride_ops.WALK_SPEED + (12 if self.to_cave else 4)
        if minimum >= origin.dwell_ms / 1000 - ride_ops.DOCK_MARGIN:
            return "approach_boarding_plank" if self.to_cave else "approach_cave_pier"
        _progress(world, self.route, "waiting_at_pier", origin)
        while self.ready():
            guid = ride_ops._docked(world, self.route, origin, minimum=minimum)
            if guid is not None:
                break
            world.pump(0.4)
        else:
            return "departure_dock_unconfirmed"
        phase, _ = ride_ops._phase(world, self.route)
        if phase is None:
            return "departure_dock_unconfirmed"
        arrival = (self.target.arrival_ms - phase) % self.route.period_ms / 1000
        if self.deadline - time.monotonic() < arrival + 12:
            return "insufficient_time_for_voyage"
        if world.play.run_speed() < _SPEED:
            return "running_speed_required"
        if not self.walk(origin, steps, guid):
            return "walk_interrupted"
        if not self.ready() or ride_ops._docked(world, self.route, origin) != guid:
            return "departure_dock_unconfirmed"
        if world.play.run_speed() < _SPEED:
            return "running_speed_required"
        if not self.to_cave:
            return _jump(world, origin, self.arc, guid, self.changed)

        world.board_natural(guid, *steps[-1])

        def blocked():
            if not self.ready() or world.transport_guid != guid or ride_ops._docked(world, self.route, origin) != guid:
                return "walk_interrupted"
            return None

        return transport_deck.walk(world, self.deck, lambda: (origin.node.position, origin.orientation), blocked)

    def cave_steps(self, origin, start):
        if math.dist(start, _CAVE) <= 12:
            steps = transport_deck.supported_path(self.cavern, start, self.launch)
            if steps is not None:
                return steps
        # The mesh near the pier is already above the sloping cave floor.
        # Omit the additional walking lift at the handoff to the VMAP path.
        world = self.world
        pier = ride_ops._world_point(origin, _CAVE_APPROACH)

        def pathfinder(a, b):
            return world.play.nav_path(a, b, allow_partial=False, z_lift=0.0)

        remaining = max(0.0, self.deadline - time.monotonic())
        if world.play.walk_to(lambda: pier, 0.25, "transport-take", [], timeout=remaining,
                              abort_fn=lambda: not self.ready(), require_path=True, fail="return",
                              pathfinder=pathfinder) != "ok":
            return None
        start = ride_ops._local_point(origin, world.pos)
        return transport_deck.supported_path(self.cavern, start, self.launch)

    def board(self, origin):
        world = self.world
        start = ride_ops._local_point(origin, world.pos)
        if self.to_cave:
            if math.dist(start, _SHIP) > 14:
                return "approach_boarding_plank"
            steps = _ship_path(world.play, self.collision, origin, self.hull, start)
            if not steps:
                return "boarding_plank_unavailable"
            self.deck = transport_deck.supported_path(self.hull, steps[-1], self.launch)
            if not self.deck or math.dist(self.deck[-1], self.launch) > 0.02:
                return "deck_path_unavailable"
        else:
            steps = self.cave_steps(origin, start)
            if steps is None or math.dist(steps[-1] if steps else ride_ops._local_point(origin, world.pos),
                                          self.launch) > 0.02:
                return "pier_unreachable"
        return self.wait_at_pier(origin, steps)

    def _sync_passenger(self, previous):
        # TaxiPath 2209 uses a same-map transport teleport on the last
        # approach. Accept only the arriving deck position on this vessel.
        world = self.world
        play = world.play
        arrival = play.teleport_arrival
        if (play.pos_corrected == self.correction + 1 and arrival and arrival is not previous
                and arrival["kind"] == "same_map" and arrival["map_id"] == self.target.node.map_id
                and ride_ops._is_transport(world, self.route)
                and arrival.get("transport_guid") == world.transport_guid):
            expected = ride_ops._world_point(self.target, world.transport_local[:3])
            if math.dist(expected, arrival["position"]) <= 0.5:
                self.correction = play.pos_corrected

    def arrive(self):
        world, target = self.world, self.target
        while self.ready() and ride_ops._is_transport(world, self.route):
            guid = ride_ops._docked(world, self.route, target, minimum=7.0)
            if guid is not None and guid == world.transport_guid:
                break
            before = world.play.teleport_arrival
            world.pump(0.4)
            if self.correction != world.play.pos_corrected:
                self._sync_passenger(before)
        else:
            return "destination_dock_unconfirmed"
        world.pos = ride_ops._world_point(target, world.transport_local[:3])
        _progress(world, self.route, "at_destination_dock", target)
        if not self.to_cave:
            return _water_exit(world, self.collision, self.hull, target, self.deadline)
        if math.dist(world.transport_local[:3], self.launch) > 0.05:
            return "boarding_position_unconfirmed"
        if world.play.run_speed() < _SPEED:
            return "running_speed_required"
        if error := _jump(world, target, self.arc, guid, self.changed):
            return error
        return "arrived" if self.walk(target, self.onward) else "walk_interrupted"

    def cross(self, origin):
        if origin is None:
            expected = _RAMP if self.to_cave else _FIN
            if math.dist(self.world.transport_local[:3], expected) > 0.25:
                return "boarding_position_unconfirmed"
        if self.to_cave or origin is not None:
            speed = self.world.play.run_speed()
            if speed < _SPEED:
                return "running_speed_required"
            self.launch = _surface(self.hull, _RAMP) if self.to_cave else _surface(self.cavern, _LEDGE)
            landing = _surface(self.cavern, _CAVE_LANDING) if self.to_cave else _surface(self.hull, _FIN)
            self.arc = _arc(self.hull, self.cavern, self.launch, landing, speed)
            if self.arc is None:
                return "jump_clearance_unconfirmed"
            if self.to_cave:
                self.onward = transport_deck.supported_path(self.cavern, landing, _CAVE)
                if not self.onward or math.dist(self.onward[-1], _CAVE) > 0.2:
                    return "cave_path_unavailable"
        if origin is not None:
            if error := self.board(origin):
                return error
            _progress(self.world, self.route, "on_deck", origin)
        return self.arrive()


def ride(world, route, origin, target, deadline):
    if world.play.flight.airborne or world.map_id != 0:
        return "character_unavailable"
    if world.play.rooted:
        return "movement_locked"
    try:
        collision = flight_route.model_data(nav)
        if collision is not None:
            return _Voyage(world, route, target, deadline, collision).cross(origin)
    except flight_route.COLLISION_ERRORS:
        pass
    return "submarine_data_unavailable"
