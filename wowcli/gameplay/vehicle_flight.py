"""Paced three-axis flight for a server-authorized vehicle driver."""

import math
import time

from navpath import water
from wowcli.gameplay import flight_route, flying_mount as flight
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


COMMANDS = {"vehicle-flight-state", "vehicle-fly"}
SPLINE_SET_FLIGHT_SPEED = 0x1DAB
SPLINE_SET_FLYING = 0x1046
SPLINE_UNSET_FLYING = 0x0DE2
SPLINE_LAYOUTS = {
    SPLINE_SET_FLIGHT_SPEED: ((1, 4, 7, 3, 2, 6, 5, 0), (5, 1, 0, 6, 2, 4, 7, 3)),
    SPLINE_SET_FLYING: ((4, 1, 2, 0, 7, 5, 3, 6), (4, 7, 1, 0, 3, 5, 6, 2)),
    SPLINE_UNSET_FLYING: ((1, 5, 7, 2, 6, 3, 0, 4), (2, 5, 4, 6, 1, 0, 7, 3)),
}


def _driver(world):
    play = world.play
    guid = world.move_guid
    if guid is None or not play.vehicle or guid != play.vehicle_guid or guid != play.vehicle_control_guid:
        return None
    return play.objs.get(guid)


def _clearance(data, collision, map_id, start, goal):
    steps = max(1, math.ceil(math.hypot(goal[0] - start[0], goal[1] - start[1]) / 3))
    for i in range(steps + 1):
        x, y, z = (a + (b - a) * i / steps for a, b in zip(start, goal))
        floor = water.ground_at(data, map_id, x, y)
        if floor is not None and z < floor - 0.2:
            return {"status": "terrain_clearance"}
    hit = flight_route.model_hit(collision, map_id, start, goal)
    if hit is not None:
        return {"status": "model_clearance", "obstacle": {"model": hit.model, "position": hit.point}}
    return None


class VehicleFlight:
    def __init__(self):
        self.reset()

    def reset(self):
        self.airborne_guid = None

    def flags(self, world):
        unit = _driver(world)
        if unit is None or not unit.movement_flags & flight.CAN_FLY:
            return 0
        airborne = unit.guid == self.airborne_guid or unit.movement_flags & flight.FLYING
        return flight.CAN_FLY | (flight.FLYING if airborne else 0)

    def _observe(self, unit, allowed, speed):
        if speed is not None:
            if not math.isfinite(speed) or speed <= 0:
                raise ValueError("invalid vehicle flight speed")
            unit.speeds["flight"] = speed
        elif allowed:
            unit.movement_flags |= flight.CAN_FLY
        else:
            unit.movement_flags &= ~(flight.CAN_FLY | flight.FLYING)
            if self.airborne_guid == unit.guid:
                self.reset()

    def receive_spline(self, world, reader, opcode):
        speed = reader.read_f32() if opcode == SPLINE_SET_FLIGHT_SPEED else None
        guid = PacketGuid()
        mask, order = SPLINE_LAYOUTS[opcode]
        guid.masks(reader, mask)
        guid.seqs(reader, order)
        if reader.remaining():
            raise ValueError("invalid spline flight update")
        unit = world.play.objs.get(guid.value())
        if unit is not None and unit.kind == "unit":
            self._observe(unit, opcode == SPLINE_SET_FLYING, speed)

    def receive_direct(self, world, opcode, guid, counter, speed):
        unit = world.play.objs.get(guid)
        if unit is None or unit.kind != "unit":
            return
        self._observe(unit, opcode == flight.SET_CAN_FLY, speed)
        position = self.position(world, unit)
        if unit is not _driver(world) or position is None or world.play.pending_worldport is not None:
            return
        if opcode == flight.SET_FLIGHT_SPEED:
            ack, fields = flight.ACK_FLIGHT_SPEED, flight.packets.FLIGHT_SPEED_ACK_FIELDS
        else:
            ack, fields = flight.ACK_CAN_FLY, flight.packets.CAN_FLY_ACK_FIELDS
        world.flight_packet(ack, fields, flags=self.flags(world), count=counter, speed=speed,
                            mover=guid, position=position, orientation=unit.o)

    def position(self, world, unit):
        return world.pos if unit.guid == self.airborne_guid else unit.position()

    def snapshot(self, world):
        unit = _driver(world)
        flags = self.flags(world)
        return {"map_id": world.map_id, "vehicle_guid": str(unit.guid) if unit else None,
                "position": self.position(world, unit) if unit else world.pos,
                "flight_authorized": bool(flags & flight.CAN_FLY), "airborne": bool(flags & flight.FLYING),
                "flight_speed_yards_per_second": unit.speeds.get("flight") if unit else None}

    def command(self, world, verb, args, terrain, collision):
        if verb == "vehicle-flight-state":
            if args:
                raise ValueError("usage: vehicle-flight-state")
            emit_data(world, "vehicle_flight_state", self.snapshot(world))
            return
        goal, timeout = flight._arguments(verb, args)
        result = self._fly(world, goal, timeout, terrain, collision)
        emit_data(world, "vehicle_flight_result", dict(self.snapshot(world), destination=goal, **result))

    def _fly(self, world, goal, timeout, terrain, collision):
        unit = _driver(world)
        if unit is None or world.play.vehicle_seat is None:
            return {"status": "not_driver"}
        speed = unit.speeds.get("flight")
        if not unit.movement_flags & flight.CAN_FLY or speed is None or not math.isfinite(speed) or speed <= 0:
            return {"status": "flight_unavailable"}

        def can_move():
            play = world.play
            return (_driver(world) is unit and unit.movement_flags & flight.CAN_FLY
                    and not play.is_dead() and not play.rooted and play.pending_worldport is None
                    and not world.on_transport and world.map_id is not None
                    and (unit.spline is None or time.time() >= unit.spline.end_t()))

        start = self.position(world, unit)
        if not can_move() or start is None:
            return {"status": "vehicle_unavailable"}
        if abs(goal[2]) > flight.MAP_COORD_LIMIT:
            raise ValueError("destination is outside the map bounds")
        distance = math.dist(start, goal)
        if distance < 0.02:
            return {"status": "arrived"}
        if distance / speed > timeout:
            return {"status": "insufficient_time"}
        data = terrain.default_data_dir() if terrain is not None else None
        if collision is None or not data:
            return {"status": "collision_data_unavailable"}
        try:
            blocked = _clearance(data, collision, world.map_id, start, goal)
        except flight_route.COLLISION_ERRORS:
            return {"status": "collision_data_unavailable"}
        if blocked is not None:
            return blocked

        world.pos = start
        if self.airborne_guid != unit.guid:
            world.orientation = unit.o
            self.airborne_guid = unit.guid
            world.flight_packet(flight.SET_FLY, flight.packets.SET_FLY_FIELDS,
                                flags=self.flags(world), mover=unit.guid)
        dx, dy, dz = (b - a for a, b in zip(start, goal))
        horizontal = math.hypot(dx, dy)
        heading = math.atan2(dy, dx) % math.tau if horizontal >= 0.02 else world.orientation
        pitch = math.atan2(dz, horizontal)
        map_id = world.map_id
        world.move_forward(start, heading, start=True, pitch=pitch)
        arrived = flight.pace_segment(world, start, goal, speed, timeout, can_move,
                                      lambda: unit.speeds["flight"],
                                      lambda point: world.move_forward(point, heading, pitch=pitch))
        if world.map_id == map_id and can_move():
            world.move_stop()
        return {"status": "arrived" if arrived else "flight_interrupted"}
