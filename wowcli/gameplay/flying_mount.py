"""Control a flying mount after the realm grants flight."""

import math
import time

from wowcli.gameplay import flight_packets as packets
from wowcli.gameplay import movement_root
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


ROUTE_COMMANDS = {"fly-route", "fly-travel"}
COMMANDS = {"fly-state", "fly-takeoff", "fly-to", "fly-land"} | ROUTE_COMMANDS
DEFAULT_TIMEOUT = 180.0
ASCENDING = 0x00200000
DESCENDING = 0x00400000
CAN_FLY = 0x00800000
FLYING = 0x01000000

SET_CAN_FLY = 0x178D
UNSET_CAN_FLY = 0x0162
SET_FLIGHT_SPEED = 0x006E
UPDATES = {SET_CAN_FLY, UNSET_CAN_FLY, SET_FLIGHT_SPEED}
ACK_CAN_FLY = 0x1052
ACK_FLIGHT_SPEED = 0x09DA
SET_FLY = 0x01F1
START_ASCEND = 0x11FA
START_DESCEND = 0x01D1
STOP_ASCEND = 0x115A
FALL_LAND = 0x08FA

GROUND_CLEARANCE = 2.0
DEFAULT_CRUISE_CLEARANCE = 25.0
LANDING_LIFT = 0.15
HEARTBEAT = 0.25
MAP_COORD_LIMIT = 533.3333 * 32 - 0.5


def decode_update(reader, opcode):
    guid = PacketGuid()
    speed = None
    if opcode == SET_FLIGHT_SPEED:
        speed = reader.read_f32()
        counter = reader.read_u32()
        guid.masks(reader, (6, 5, 0, 4, 1, 7, 3, 2))
        guid.seqs(reader, (0, 7, 4, 5, 6, 2, 3, 1))
    elif opcode == SET_CAN_FLY:
        guid.masks(reader, (6, 1, 4, 0, 3, 7, 5, 2))
        guid.seqs(reader, (4, 2))
        counter = reader.read_u32()
        guid.seqs(reader, (6, 3, 1, 0, 7, 5))
    else:
        guid.masks(reader, (6, 5, 0, 4, 3, 7, 2, 1))
        guid.seqs(reader, (4, 5, 7))
        counter = reader.read_u32()
        guid.seqs(reader, (6, 2, 3, 1, 0))
    if reader.remaining() or (speed is not None and (not math.isfinite(speed) or speed <= 0)):
        raise ValueError("invalid flight movement update")
    return guid.value(), counter, speed


class Flight:
    def __init__(self):
        self.authorized = False
        self.airborne = False
        self.speed = None
        self.pending = []

    @property
    def flags(self):
        return (CAN_FLY | (FLYING if self.airborne else 0)) if self.authorized else 0

    def observe_self(self, movement):
        flags = movement.get("mflags", 0)
        self.authorized = bool(flags & CAN_FLY)
        self.airborne = self.authorized and bool(flags & FLYING)
        speed = movement.get("speeds", {}).get("flight")
        if speed is not None and math.isfinite(speed) and speed > 0:
            self.speed = speed

    def receive(self, world, reader, opcode):
        guid, counter, speed = decode_update(reader, opcode)
        if guid != world.char_guid:
            return
        if opcode == SET_FLIGHT_SPEED:
            self.speed = speed
        else:
            self.authorized = opcode == SET_CAN_FLY
            if not self.authorized:
                self.airborne = False
        self.pending.append((opcode, counter, speed))

    def acknowledge(self, world):
        if not self.pending or world.pos is None or world.play.pending_worldport is not None:
            return
        flags = self.flags | (movement_root.FLAG if world.play.rooted else 0)
        for opcode, counter, speed in self.pending:
            if opcode == SET_FLIGHT_SPEED:
                world.flight_packet(ACK_FLIGHT_SPEED, packets.FLIGHT_SPEED_ACK_FIELDS,
                                    flags=flags, count=counter, speed=speed)
            else:
                world.flight_packet(ACK_CAN_FLY, packets.CAN_FLY_ACK_FIELDS, flags=flags, count=counter)
        self.pending.clear()

    def snapshot(self, world, observe_mount):
        return {"map_id": world.map_id, "position": world.pos, "mounted": observe_mount()["mounted"],
                "flight_authorized": self.authorized, "airborne": self.airborne,
                "flight_speed_yards_per_second": self.speed}

    def available(self, world):
        play = world.play
        return (world.pos is not None and world.map_id is not None and play.pending_worldport is None
                and not play.is_dead() and not play.rooted and not play.vehicle and not play.on_taxi()
                and not world.on_transport and world._mguid() == world.char_guid)

    def command(self, world, verb, args, observe_mount, terrain):
        if verb == "fly-state":
            if args:
                raise ValueError("usage: fly-state")
            emit_data(world, "flight_state", self.snapshot(world, observe_mount))
            return

        if verb in ROUTE_COMMANDS:
            self._route_command(world, verb, args, observe_mount, terrain)
            return

        value, timeout = _arguments(verb, args)
        status = self._readiness(world, observe_mount)
        if status is None:
            if verb == "fly-takeoff" and self.airborne:
                status = "already_airborne"
            elif verb != "fly-takeoff" and not self.airborne:
                status = "not_airborne"
            elif terrain is None:
                status = "terrain_unavailable"
            else:
                status = self._flight(world, verb, value, timeout, terrain)
        emit_data(world, "flight_result", dict(self.snapshot(world, observe_mount), status=status, command=verb))

    def _readiness(self, world, observe_mount):
        if not self.available(world):
            return "character_unavailable"
        if not observe_mount()["mounted"]:
            return "not_mounted"
        if not self.authorized or self.speed is None:
            return "flight_unavailable"
        return None

    def _route_command(self, world, verb, args, observe_mount, terrain):
        destination, timeout = _arguments(verb, args)
        status = self._readiness(world, observe_mount) if verb == "fly-travel" else None
        if status:
            plan = {"status": status}
        elif world.map_id is None or world.pos is None:
            plan = {"status": "position_unavailable"}
        elif terrain is None:
            plan = {"status": "terrain_unavailable"}
        else:
            try:
                plan = plan_flight(terrain, world.map_id, world.pos, destination)
            except (OSError, RuntimeError, ValueError):
                plan = {"status": "terrain_unavailable"}
        if verb == "fly-route":
            emit_data(world, "flight_plan", plan)
            return

        status = plan["status"]
        if status == "planned":
            status = self._follow_plan(world, plan, timeout)
        report = dict(self.snapshot(world, observe_mount), status=status, command=verb)
        if plan["status"] == "planned":
            report["waypoints"] = plan["waypoints"]
        emit_data(world, "flight_result", report)

    def _follow_plan(self, world, plan, timeout):
        takeoff, cruise, landing = plan["waypoints"]
        vertical_speed = min(self.speed, 7.0)
        total = (abs(takeoff[2] - world.pos[2]) + abs(landing[2] - cruise[2])) / vertical_speed
        total += math.dist(takeoff, cruise) / self.speed
        if total > timeout:
            return "insufficient_time"
        deadline = time.monotonic() + timeout

        def remaining():
            return max(0.0, deadline - time.monotonic())

        if not self.airborne:
            self._set_airborne(world, True)
        if takeoff[2] > world.pos[2] and not self._vertical(world, world.pos, takeoff, remaining()):
            return "flight_interrupted"
        if math.dist(world.pos, cruise) > 0.001 and self._advance(world, world.pos, cruise, remaining()) != "arrived":
            return "flight_interrupted"
        if not self._vertical(world, world.pos, landing, remaining()):
            return "flight_interrupted"
        self._set_airborne(world, False)
        return "landed"

    def _flight(self, world, verb, value, timeout, terrain):
        start = world.pos
        try:
            if verb == "fly-to":
                if math.dist(start, value) / self.speed > timeout:
                    return "insufficient_time"
                clearance = _clear_route(terrain, world.map_id, start, value)
                if clearance is not None:
                    return clearance
                goal = value
            else:
                ground = _surface(terrain, world.map_id, start)
                if ground is None:
                    return "terrain_unavailable"
                goal = (*start[:2], ground + (value if verb == "fly-takeoff" else LANDING_LIFT))
        except (OSError, RuntimeError, ValueError):
            return "terrain_unavailable"

        if verb == "fly-takeoff":
            if ground > start[2] + LANDING_LIFT:
                return "takeoff_surface_unavailable"
            if goal[2] <= start[2]:
                return "invalid_takeoff_height"
        if verb == "fly-land" and goal[2] > start[2] + LANDING_LIFT:
            return "landing_surface_unavailable"
        if verb == "fly-to":
            return self._advance(world, start, goal, timeout)
        if math.dist(start, goal) / min(self.speed, 7.0) > timeout:
            return "insufficient_time"
        if verb == "fly-takeoff":
            self._set_airborne(world, True)
        if not self._vertical(world, start, goal, timeout):
            return "flight_interrupted"
        if verb == "fly-land":
            self._set_airborne(world, False)
            return "landed"
        return "airborne"

    def _set_airborne(self, world, active):
        if active:
            world.play.posture.stand_for_movement(world)
        self.airborne = active
        opcode, fields = (SET_FLY, packets.SET_FLY_FIELDS) if active else (FALL_LAND, packets.FALL_LAND_FIELDS)
        world.flight_packet(opcode, fields, flags=self.flags)
        if not active:
            world.pump(0.3)

    def _vertical(self, world, start, goal, timeout):
        if timeout <= 0:
            return False
        ascending = goal[2] >= start[2]
        movement = ASCENDING if ascending else DESCENDING
        opcode, fields = (START_ASCEND, packets.START_ASCEND_FIELDS) if ascending else (START_DESCEND, packets.START_DESCEND_FIELDS)
        map_id = world.map_id
        world.flight_packet(opcode, fields, flags=self.flags | movement)
        arrived = self._segment(world, start, goal, min(self.speed, 7.0), timeout,
                                lambda point: world.flight_heartbeat(point, movement))
        if world.map_id == map_id and self.authorized and self.airborne and world.play.pending_worldport is None:
            world.flight_packet(STOP_ASCEND, packets.STOP_ASCEND_FIELDS, flags=self.flags)
        return arrived

    def _advance(self, world, start, goal, timeout):
        dx, dy, dz = (b - a for a, b in zip(start, goal))
        horizontal = math.hypot(dx, dy)
        if horizontal < 0.02:
            heading = world.orientation
        else:
            heading = math.atan2(dy, dx) % math.tau
        pitch = math.atan2(dz, horizontal) if math.dist(start, goal) else 0.0
        map_id = world.map_id
        world.move_forward(start, heading, start=True, pitch=pitch)
        arrived = self._segment(world, start, goal, self.speed, timeout,
                                lambda point: world.move_forward(point, heading, pitch=pitch))
        if world.map_id == map_id and self.authorized and self.airborne and world.play.pending_worldport is None:
            world.move_stop()
        return "arrived" if arrived else "flight_interrupted"

    def _segment(self, world, start, goal, speed, timeout, move):
        map_id = world.map_id
        corrected = world.play.pos_corrected
        deadline = time.monotonic() + timeout
        distance = math.dist(start, goal)
        if not distance:
            return True
        travelled = 0.0
        while travelled < distance:
            current_speed = min(speed, self.speed)
            interval = min(HEARTBEAT, (distance - travelled) / current_speed)
            world.pump(interval)
            if (not self.authorized or not self.airborne or not self.available(world)
                    or world.map_id != map_id or world.play.pos_corrected != corrected or time.monotonic() > deadline):
                return False
            travelled += min(current_speed, self.speed) * interval
            if distance - travelled < 0.001:
                travelled = distance
            fraction = travelled / distance
            move(tuple(a + (b - a) * fraction for a, b in zip(start, goal)))
        return True


def _surface(terrain, map_id, point):
    levels = terrain.height(map_id, point[0], point[1], all_levels=True)
    return max(levels) if levels else None


def _terrain_profile(terrain, map_id, start, goal):
    steps = max(1, math.ceil(math.hypot(goal[0] - start[0], goal[1] - start[1]) / 5.0))
    for index in range(steps + 1):
        fraction = index / steps
        x, y = (a + (b - a) * fraction for a, b in zip(start[:2], goal[:2]))
        yield fraction, _surface(terrain, map_id, (x, y))


def _clear_route(terrain, map_id, start, goal):
    for fraction, floor in _terrain_profile(terrain, map_id, start, goal):
        if floor is None:
            return "terrain_unavailable"
        height = start[2] + (goal[2] - start[2]) * fraction
        if height < floor + GROUND_CLEARANCE:
            return "terrain_clearance"
    return None


def plan_flight(terrain, map_id, start, destination):
    ground = []
    for _, floor in _terrain_profile(terrain, map_id, start, destination):
        if floor is None:
            return {"status": "terrain_unavailable"}
        ground.append(floor)
    if ground[0] > start[2] + LANDING_LIFT:
        return {"status": "takeoff_surface_unavailable"}
    height = max(start[2], max(ground) + DEFAULT_CRUISE_CLEARANCE)
    return {"status": "planned", "map_id": map_id, "departure": start, "cruise_height": height,
            "waypoints": [(*start[:2], height), (*destination, height), (*destination, ground[-1] + LANDING_LIFT)]}


def _arguments(verb, args):
    args = list(args)
    timeout = DEFAULT_TIMEOUT
    if verb != "fly-route" and args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be positive")
    if verb == "fly-takeoff":
        if len(args) > 1:
            raise ValueError("usage: fly-takeoff [HEIGHT] [timeout=SECONDS]")
        value = float(args[0]) if args else 12.0
        if not math.isfinite(value) or value < GROUND_CLEARANCE:
            raise ValueError("takeoff height must be at least two yards")
    elif verb == "fly-to" or verb in ROUTE_COMMANDS:
        names = "X,Y,Z" if verb == "fly-to" else "X,Y"
        if len(args) != 1:
            suffix = "" if verb == "fly-route" else " [timeout=SECONDS]"
            raise ValueError(f"usage: {verb} {names}{suffix}")
        value = tuple(float(piece) for piece in args[0].split(","))
        if len(value) != names.count(",") + 1 or not all(math.isfinite(point) for point in value):
            raise ValueError(f"destination must contain finite {names} coordinates")
        if any(abs(point) > MAP_COORD_LIMIT for point in value[:2]):
            raise ValueError("destination is outside the map bounds")
    else:
        if args:
            raise ValueError("usage: fly-land [timeout=SECONDS]")
        value = None
    return value, timeout
