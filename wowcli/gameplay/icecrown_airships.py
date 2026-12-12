"""Visit the moving faction airships over Icecrown using an ordinary flying mount."""

import math
import time

from navpath import nav, water
from wowcli.factions import FACTION_BY_RACE
from wowcli.gameplay import flight_route, mounts, transport_deck as deck, transports
from wowcli.gameplay.vehicles import passenger_pose
from wowcli.session import emit_data
from wowcli.transport_data import ICECROWN_AIRSHIPS


MAP_ID = 571
# Both patrols and their superstructures fit below this altitude. There is
# no ground dock. Follow the ship's heading through the final vertical leg.
CRUISE_Z = 950.0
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


def _clear(collision, start, end):
    # Terrain tiles also cover the steep cliffs with no walkable mesh.
    steps = max(1, math.ceil(math.dist(start[:2], end[:2]) / 5.0))
    directory = nav.default_data_dir()
    for i in range(steps + 1):
        point = tuple(a + (b - a) * i / steps for a, b in zip(start, end))
        height = water.ground_at(directory, MAP_ID, *point[:2])
        if height is None:
            return "terrain_unavailable"
        if height > point[2] + 0.5:
            return "terrain_clearance"
    if flight_route.model_hit(collision, MAP_ID, start, end) is not None:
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


def _flight_blocker(world):
    me = world.play.me()
    if not me or not (me.unit_flags & mounts.UNIT_FLAG_MOUNT):
        return "not_mounted"
    flight = world.play.flight
    if not flight.authorized or not flight.speed or flight.speed < 7:
        return "flight_unavailable"
    return None


class Visit:
    def __init__(self, world, route, guid, collision, deadline):
        self.world = world
        self.route = route
        self.ship = ICECROWN_AIRSHIPS[route.entry]
        self.flight = world.play.flight
        self.guid = guid
        self.collision = collision
        self.hit = deck.model_ray(collision, self.ship.model, 1.0)
        self.deadline = deadline
        self.correction = world.play.pos_corrected

    def remaining(self):
        return max(0.0, self.deadline - time.monotonic())

    def progress(self, status):
        emit_data(self.world, "transport_ride_progress", {"entry": self.route.entry, "map_id": MAP_ID,
                                                         "status": status})

    def phase(self):
        obj = self.world.play.objs[self.guid]
        sample, when = obj.transport_progress
        return sample + int(max(0, time.monotonic() - when) * 1000)

    def frame(self):
        return self.route.track.pose(self.phase())

    def blocked(self, aboard=True):
        world = self.world
        play = world.play
        if not self.remaining():
            return "timed_out"
        if (world.map_id != MAP_ID or play.pending_worldport is not None or play.is_dead() or play.vehicle
                or play.on_taxi() or play.pos_corrected != self.correction):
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
        above = (*start[:2], max(start[2], CRUISE_Z))
        climb = above[2] - start[2]
        aim = _intercept(self.route.track, self.phase(), self.ship.landing, above, flight.speed)
        if climb / 7 + math.dist(above, aim) / flight.speed > self.remaining():
            return "insufficient_time_for_voyage"
        if climb and (error := _clear(self.collision, start, above)):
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
            goal = _intercept(self.route.track, self.phase(), self.ship.landing, world.pos, flight.speed)
            if math.dist(world.pos, goal) < 0.8:
                return None
            if error := _clear(self.collision, world.pos, goal):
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
                point, _ = passenger_pose(*self.frame(), (*self.ship.landing, 0))
                if math.dist(world.pos[:2], point[:2]) > LANDING_RADIUS:
                    return "airship_moved"
                speed = flight.speed
                interval = min(0.25, self.remaining())
                world.pump(interval)
                if error := self.blocked(False):
                    return error
                point, _ = passenger_pose(*self.frame(), (*self.ship.landing, 0))
                goal = (*point[:2], CRUISE_Z if ascending else point[2])
                target = _follow(world.pos, goal, min(speed, flight.speed) * interval)
                if target is None:
                    return "airship_moved"
                if error := _clear(self.collision, world.pos, target):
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
            if moving and flight.airborne and world.map_id == MAP_ID and world.play.pending_worldport is None:
                world.move_stop()

    def board(self):
        if error := self.cruise() or self.transfer(False):
            return error
        self.world.board_natural(self.guid, *self.ship.landing)
        self.flight._set_airborne(self.world, False)
        self.progress("on_deck")
        return self.blocked()

    def walk(self, point, stop_range):
        if error := self.blocked():
            return error
        path = deck.supported_path(self.hit, self.world.transport_local[:3], point, stop_range=stop_range)
        if path is None:
            return "deck_path_unavailable"
        return deck.walk(self.world, path, self.frame, self.blocked)

    def depart(self):
        world = self.world
        if error := self.blocked():
            return error
        # The cabin can remove a mount and prevent summoning it again.
        # Let an unmounted player walk into the open and retry from there.
        if math.dist(world.transport_local[:3], self.ship.landing) > 0.35:
            self.progress("returning_to_deck")
            if error := self.walk(self.ship.landing, 0.15):
                return error
        if error := _flight_blocker(world):
            return error
        position, heading = passenger_pose(*self.frame(), world.transport_local)
        if (CRUISE_Z - position[2]) / self.flight.speed + 1 > self.remaining():
            return "insufficient_time_for_voyage"
        world.pos, world.orientation = position, heading
        world.leave_transport_natural()
        self.flight._set_airborne(world, True)
        return self.transfer(True)

    def npc(self):
        world = self.world

        def onboard():
            return deck.in_reach(world, world.play.objects_of(self.ship.npc, ("unit",)), 80.0, lambda obj: obj.alive())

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


def visit(world, route, selector, deadline):
    ship = ICECROWN_AIRSHIPS[route.entry]
    leaving = selector == "depart"
    if not leaving and selector != f"npc={ship.npc}":
        return {"status": "npc_route_unavailable" if selector.startswith("npc=") else "destination_dock_unavailable"}
    if world.map_id != MAP_ID or route.track is None or route.display_id != ship.model:
        return {"status": "transport_route_unavailable"}
    if FACTION_BY_RACE.get(world.char_race) != ship.faction:
        return {"status": "wrong_faction", "required_faction": ship.faction}
    sample = transports._observation(world, route, time.monotonic())
    if sample["status"] != "observed":
        return {"status": "transport_unobserved"}
    guid = int(sample["guid"])
    if world.on_transport:
        if world.transport_guid != guid or world.transport_local is None:
            return {"status": "passenger_unconfirmed"}
    elif leaving:
        return {"status": "passenger_unconfirmed"}
    elif error := _flight_blocker(world):
        return {"status": error}
    if world.play.rooted or world._mguid() != world.char_guid:
        return {"status": "movement_locked"}
    try:
        collision = flight_route.model_data(nav)
        if not collision:
            return {"status": "collision_data_unavailable"}
        trip = Visit(world, route, guid, collision, deadline)
        if not _open_deck(trip.hit, ship.landing):
            return {"status": "deck_path_unavailable"}
        if leaving:
            return {"status": trip.depart() or "airborne"}
        if not world.on_transport and (error := trip.board()):
            return {"status": error}
        return dict(trip.npc(), npc_entry=ship.npc)
    except flight_route.COLLISION_ERRORS:
        return {"status": "collision_data_unavailable"}
