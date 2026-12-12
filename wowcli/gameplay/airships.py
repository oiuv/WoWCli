"""Visit a moving airship on a flying mount, then walk to an onboard quest giver."""

import math
import time

from navpath import nav, water
from wowcli.factions import FACTION_BY_RACE
from wowcli.gameplay import flight_route, mounts, transport_deck as deck, transports
from wowcli.gameplay.vehicles import passenger_pose
from wowcli.session import emit_data
from wowcli.transport_data import AIRSHIPS


LANDING_RADIUS = 2.0
NPC_RANGE = 3.0


def _open_deck(hit, landing):
    x, y, z = landing
    for dx, dy in ((0, 0), (2, 0), (-2, 0), (0, 2), (0, -2)):
        point = (x + dx, y + dy)
        depth = hit((*point, 140.0), (*point, z - 1.0))
        if depth is None or abs(140.0 - depth - z) > 0.55:
            return False
    return True


def _clear(collision, map_id, start, end):
    # Terrain tiles also cover the steep cliffs with no walkable mesh.
    steps = max(1, math.ceil(math.dist(start[:2], end[:2]) / 5.0))
    directory = nav.default_data_dir()
    for i in range(steps + 1):
        point = tuple(a + (b - a) * i / steps for a, b in zip(start, end))
        height = water.ground_at(directory, map_id, *point[:2])
        if height is None:
            return "terrain_unavailable"
        if height > point[2] + 0.5:
            return "terrain_clearance"
    if flight_route.model_hit(collision, map_id, start, end) is not None:
        return "model_clearance"
    return None


def _follow(start, goal, budget):
    """Follow horizontal drift first and spend the remaining movement on height."""
    distance = math.dist(start[:2], goal[:2])
    if distance > budget:
        return None
    vertical = math.sqrt(max(0, budget**2 - distance**2))
    dz = max(-vertical, min(vertical, goal[2] - start[2]))
    return goal[0], goal[1], start[2] + dz


def _intercept(track, phase, offset, start, speed):
    """Iterate to the point above the deck when the rider will reach it."""
    seconds = 0
    for _ in range(5):
        origin, heading = track.pose(phase + int(seconds * 1000))
        point, _ = passenger_pose(origin, heading, (*offset, 0))
        seconds = math.dist(start[:2], point[:2]) / speed
    return *point[:2], start[2]


class Visit:
    def __init__(self, world, route, guid, collision, deadline, target=None):
        self.world = world
        self.route = route
        self.ship = AIRSHIPS[route.entry]
        self.deck = target or self.ship.decks[0]
        self.flight = world.play.flight
        self.guid = guid
        self.collision = collision
        self.hit = deck.model_ray(collision, self.ship.model, 1.0)
        self.deadline = deadline
        self.correction = world.play.pos_corrected
        self.arrival = getattr(world.play, "teleport_arrival", None)

    def remaining(self):
        return max(0.0, self.deadline - time.monotonic())

    def progress(self, status):
        emit_data(self.world, "transport_ride_progress", {"entry": self.route.entry, "map_id": self.ship.map_id,
                                                         "status": status})

    def phase(self):
        obj = self.world.play.objs[self.guid]
        sample, when = obj.transport_progress
        return sample + int(max(0, time.monotonic() - when) * 1000)

    def frame(self):
        return self.route.track.pose(self.phase())

    def _resume_patrol(self):
        # Transport::TeleportTransport repositions passengers at the start of each lap.
        # Only accept a new correction at the expected offset on this same ship.
        world, play = self.world, self.world.play
        arrival = getattr(play, "teleport_arrival", None)
        if (self.route.patrol_map != world.map_id or not world.on_transport
                or world.transport_guid != self.guid or world.transport_local is None
                or play.pos_corrected != self.correction + 1 or not arrival or arrival is self.arrival
                or arrival["kind"] != "same_map" or arrival["map_id"] != world.map_id
                or arrival.get("transport_guid") != self.guid):
            return
        expected, _ = passenger_pose(*self.route.track.pose(0), world.transport_local)
        if math.dist(expected, arrival["position"]) <= 2.0:
            self.correction, self.arrival = play.pos_corrected, arrival
            self.progress("patrol_resumed")

    def blocked(self, aboard=True):
        world = self.world
        play = world.play
        if not self.remaining():
            return "timed_out"
        if aboard and play.pos_corrected != self.correction:
            self._resume_patrol()
        if (world.map_id != self.ship.map_id or play.pending_worldport is not None or play.is_dead()
                or play.vehicle or play.on_taxi() or play.pos_corrected != self.correction):
            return "character_unavailable"
        if play.rooted:
            return "movement_locked"
        obj = play.objs.get(self.guid)
        if obj is None or obj.transport_progress is None:
            return "transport_unobserved"
        if aboard:
            if not world.on_transport or world.transport_guid != self.guid or world.transport_local is None:
                return "passenger_unconfirmed"
        elif not self.flight.authorized or not self.flight.airborne or not self.flight.available(world):
            return "flight_interrupted"
        return None

    def cruise(self):
        world, flight = self.world, self.flight
        start = world.pos
        above = (*start[:2], max(start[2], self.ship.cruise_z))
        climb = above[2] - start[2]
        aim = _intercept(self.route.track, self.phase(), self.deck.landing, above, flight.speed)
        if climb / 7 + math.dist(above, aim) / flight.speed > self.remaining():
            return "insufficient_time_for_voyage"
        if climb and (error := _clear(self.collision, self.ship.map_id, start, above)):
            return error
        self.progress("taking_off")
        if not flight.airborne:
            flight._set_airborne(world, True)
        if climb and not flight._vertical(world, start, above, self.remaining()):
            return "flight_interrupted"

        self.progress("approaching_airship")
        for _ in range(4):
            if error := self.blocked(False):
                return error
            goal = _intercept(self.route.track, self.phase(), self.deck.landing, world.pos, flight.speed)
            if math.dist(world.pos, goal) < 0.8:
                return None
            if error := _clear(self.collision, self.ship.map_id, world.pos, goal):
                return error
            result = flight._advance(world, world.pos, goal, self.remaining())
            if result != "arrived":
                return result
        return "airship_moved"

    def transfer(self, ascending):
        """Stay over the same clear spot as the ship moves and turns."""
        world, flight = self.world, self.flight
        self.progress("departing_airship" if ascending else "landing_on_airship")
        moving = False
        try:
            while True:
                if error := self.blocked(False):
                    return error
                point, _ = passenger_pose(*self.frame(), (*self.deck.landing, 0))
                if math.dist(world.pos[:2], point[:2]) > LANDING_RADIUS:
                    return "airship_moved"
                speed = flight.speed
                interval = min(0.25, self.remaining())
                world.pump(interval)
                if error := self.blocked(False):
                    return error
                point, _ = passenger_pose(*self.frame(), (*self.deck.landing, 0))
                goal = (*point[:2], self.ship.cruise_z if ascending else point[2])
                target = _follow(world.pos, goal, min(speed, flight.speed) * interval)
                if target is None:
                    return "airship_moved"
                if error := _clear(self.collision, self.ship.map_id, world.pos, target):
                    return error
                dx, dy, dz = (b - a for a, b in zip(world.pos, target))
                heading = math.atan2(dy, dx) % math.tau
                pitch = math.atan2(dz, math.hypot(dx, dy))
                if not moving:
                    world.move_forward(world.pos, heading, start=True, pitch=pitch)
                    moving = True
                world.move_forward(target, heading, pitch=pitch)
                if abs(goal[2] - target[2]) < 0.001:
                    return None
        finally:
            if (moving and flight.airborne and world.map_id == self.ship.map_id
                    and world.play.pending_worldport is None):
                world.move_stop()

    def board(self):
        if error := self.cruise() or self.transfer(False):
            return error
        self.world.board_natural(self.guid, *self.deck.landing)
        self.flight._set_airborne(self.world, False)
        self.progress("on_deck")
        return self.blocked()

    def walk(self, point, stop_range):
        if error := self.blocked():
            return error
        segments = deck.walking_segments(self.hit, self.world.transport_local[:3], point, stop_range,
                                         (self.deck.landing, *self.deck.turns))
        if segments is None:
            return "deck_path_unavailable"
        for path in segments:
            if error := deck.walk(self.world, path, self.frame, self.blocked):
                return error
        return None

    def depart(self):
        world = self.world
        if error := self.blocked():
            return error
        # The cabin can remove a mount and prevent summoning it again.
        # Let an unmounted player walk into the open and retry from there.
        if math.dist(world.transport_local[:3], self.deck.landing) > 0.35:
            self.progress("returning_to_deck")
            if error := self.walk(self.deck.landing, 0.15):
                return error
        if error := mounts.flight_blocker(world):
            return error
        position, heading = passenger_pose(*self.frame(), world.transport_local)
        if (self.ship.cruise_z - position[2]) / self.flight.speed + 1 > self.remaining():
            return "insufficient_time_for_voyage"
        world.pos, world.orientation = position, heading
        world.leave_transport_natural()
        self.flight._set_airborne(world, True)
        return self.transfer(True)

    def npc(self):
        world = self.world

        def onboard():
            return deck.in_reach(world, world.play.objects_of(self.deck.npc, ("unit",)), 80.0, lambda obj: obj.alive())

        world.play._wait(lambda: onboard() or self.blocked(), min(5, self.remaining()))
        if error := self.blocked():
            return {"status": error}
        npc = onboard()
        if not npc:
            return {"status": "onboard_npc_unavailable"}
        target = npc.deck_attachment[1][:3]
        if math.dist(world.transport_local[:3], target) > NPC_RANGE:
            if error := self.walk(target, 2.2):
                return {"status": error}
            npc = onboard()
        if npc is None or math.dist(world.transport_local[:3], npc.deck_attachment[1][:3]) > NPC_RANGE:
            return {"status": "onboard_npc_unavailable"}
        return {"status": "arrived", "npc_guid": str(npc.guid)}


def approach(world, entry, kinds, radius, timeout, pred, exclude):
    """Resolve an ordinary interaction without walking the terrain below an airship."""
    play = world.play
    obj = play.objs.get(world.transport_guid)
    if obj is None or obj.entry not in AIRSHIPS:
        return None
    ship = AIRSHIPS[obj.entry]
    if (world.map_id != ship.map_id or play.vehicle or world._mguid() != world.char_guid
            or obj.transport_progress is None):
        raise ValueError("airship_unavailable")
    target = deck.in_reach(world, play.objects_of(entry, kinds), math.inf, pred, exclude)
    if target is None:
        raise ValueError(f"onboard_target_unavailable entry={entry}")
    current = ship.deck_at(world.transport_local)
    point = target.deck_attachment[1][:3]
    if ship.deck_at(point) != current:
        raise ValueError(f"different_deck entry={entry}")
    route = transports.tracked_route(world, obj)
    if route is None or route.display_id != ship.model:
        raise ValueError("transport_route_unavailable")
    try:
        collision = flight_route.model_data(nav)
        if collision is None:
            status = "collision_data_unavailable"
        else:
            trip = Visit(world, route, obj.guid, collision, time.monotonic() + timeout, current)
            status = trip.walk(point, max(0., radius - 0.8))
    except flight_route.COLLISION_ERRORS as error:
        raise ValueError("collision_data_unavailable") from error
    if status:
        raise ValueError(f"{status} entry={entry}")
    candidate = play.objs.get(target.guid)
    if (candidate is None or not deck.in_reach(world, [candidate], radius, pred, exclude)
            or candidate.entry != entry):
        raise ValueError(f"onboard_target_unavailable entry={entry}")
    return candidate


def visit(world, route, selector, deadline):
    ship = AIRSHIPS[route.entry]
    leaving = selector == "depart"
    target = next((d for d in ship.decks if selector == f"npc={d.npc}"), None)
    if target is None and selector not in ("board", "depart"):
        return {"status": "npc_route_unavailable" if selector.startswith("npc=") else "destination_dock_unavailable"}
    if world.map_id != ship.map_id or route.track is None or route.display_id != ship.model:
        return {"status": "transport_route_unavailable"}
    if ship.faction and FACTION_BY_RACE.get(world.char_race) != ship.faction:
        return {"status": "wrong_faction", "required_faction": ship.faction}
    sample = transports._observation(world, route, time.monotonic())
    if sample["status"] != "observed":
        return {"status": "transport_unobserved"}
    guid = int(sample["guid"])
    current = None
    if world.on_transport:
        if world.transport_guid != guid or world.transport_local is None:
            return {"status": "passenger_unconfirmed"}
        current = ship.deck_at(world.transport_local)
    elif leaving:
        return {"status": "passenger_unconfirmed"}
    elif error := mounts.flight_blocker(world):
        return {"status": error}
    if world.play.rooted or world._mguid() != world.char_guid:
        return {"status": "movement_locked"}
    try:
        collision = flight_route.model_data(nav)
        if not collision:
            return {"status": "collision_data_unavailable"}
        destination = target or current or ship.decks[0]
        trip = Visit(world, route, guid, collision, deadline, destination)
        if not _open_deck(trip.hit, destination.landing):
            return {"status": "deck_path_unavailable"}
        if leaving:
            return {"status": trip.depart() or "airborne"}
        if current and current != destination:
            # The cabin and the roof have separate entrances from the air.
            if not _open_deck(trip.hit, current.landing):
                return {"status": "deck_path_unavailable"}
            previous = Visit(world, route, guid, collision, deadline, current)
            if error := previous.depart():
                return {"status": error}
        if not world.on_transport and (error := trip.board()):
            return {"status": error}
        if selector == "board":
            return {"status": "boarded"}
        return dict(trip.npc(), npc_entry=destination.npc)
    except flight_route.COLLISION_ERRORS:
        return {"status": "collision_data_unavailable"}
