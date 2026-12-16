"""Player-side knockback movement using extracted terrain and static collision."""

from dataclasses import dataclass
import math
import time

from navpath import water
from wowcli.gameplay import flight_route, swimming
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


START, ACK = 0x0562, 0x00F2
GRAVITY = 19.291105
HEARTBEAT = 0.10
# MovementStructures.cpp, MovementKnockBackAck (build 18414).
ACK_FIELDS = (
    "Count", "PositionX", "PositionZ", "PositionY", "HasGuidByte5", "HasCounter", "HasTimestamp",
    "HasMovementFlags2", "ZeroBit", "HasTransportData", "HasSplineElevation", "HasGuidByte3", "HasPitch",
    "ForcesCount", "HasGuidByte1", "HasMovementFlags", "HasGuidByte7", "HasGuidByte6", "HasGuidByte4",
    "HasGuidByte0", "HasOrientation", "HasGuidByte2", "ZeroBit", "HasFallData", "ZeroBit",
    "MovementFlags", "HasTransportGuidByte2", "HasTransportTime3", "HasTransportGuidByte3",
    "HasTransportGuidByte1", "HasTransportGuidByte4", "HasTransportGuidByte6", "HasTransportGuidByte0",
    "HasTransportTime2", "HasTransportGuidByte5", "HasTransportGuidByte7", "HasFallDirection",
    "MovementFlags2", "GuidByte4", "GuidByte1", "GuidByte0", "GuidByte2", "GuidByte5", "GuidByte3",
    "Forces", "GuidByte7", "GuidByte6", "TransportTime3", "TransportTime2", "TransportTime",
    "TransportPositionX", "TransportPositionY", "TransportGuidByte7", "TransportSeat",
    "TransportGuidByte1", "TransportPositionZ", "TransportOrientation", "TransportGuidByte6",
    "TransportGuidByte2", "TransportGuidByte3", "TransportGuidByte0", "TransportGuidByte4",
    "TransportGuidByte5", "FallHorizontalSpeed", "FallSinAngle", "FallCosAngle", "FallVerticalSpeed",
    "FallTime", "SplineElevation", "Pitch", "Timestamp", "Orientation", "Counter",
)


@dataclass(frozen=True)
class Launch:
    guid: int
    counter: int
    horizontal: float
    vertical: float  # The wire value is negative for an upward launch.
    sine: float
    cosine: float

    def position(self, origin, elapsed):
        x, y, z = origin
        distance = self.horizontal * elapsed
        return (x + distance * self.cosine, y + distance * self.sine,
                z - self.vertical * elapsed - 0.5 * GRAVITY * elapsed ** 2)


def decode(reader):
    horizontal, sine, vertical = reader.read_f32(), reader.read_f32(), reader.read_f32()
    counter, cosine = reader.read_u32(), reader.read_f32()
    guid = PacketGuid()
    guid.masks(reader, (2, 0, 7, 1, 4, 6, 5, 3))
    guid.seqs(reader, (6, 0, 7, 5, 4, 3, 1, 2))
    if (reader.remaining() or not all(math.isfinite(n) for n in (horizontal, vertical, sine, cosine))
            or horizontal < 0 or not math.isclose(math.hypot(sine, cosine), 1, abs_tol=0.001)):
        raise ValueError("invalid knockback")
    return Launch(guid.value(), counter, horizontal, vertical, sine, cosine)


def _terrain_contact(data, map_id, origin, launch, start, end):
    """Refine a crossing of the extracted ground. Holes have no support."""
    for _ in range(12):
        middle = (start + end) / 2
        x, y, z = launch.position(origin, middle)
        ground = water.ground_at(data, map_id, x, y)
        if ground is None or not math.isfinite(ground):
            return None
        if z > ground:
            start = middle
        else:
            end = middle
    if abs(z - ground) > 0.02:
        return None
    return middle, (x, y, ground)


def landing(collision, map_id, origin, launch, data=None, *, time_limit=4.0):
    """Stop at the first descending contact with a floor, never at a wall or ceiling."""
    for frame in range(1, math.ceil(time_limit / 0.05) + 1):
        # Overlap the rays since first_hit excludes the first 0.02 yards.
        end = min(frame * 0.05, time_limit)
        start = max(0.0, end - 0.055)
        a, b = launch.position(origin, start), launch.position(origin, end)
        hit = collision.first_hit(map_id, a, b)
        if hit is not None:
            fraction = math.dist(a, hit.point) / math.dist(a, b)
            end = start + (end - start) * fraction
            b = hit.point

        x, y, z = b
        if data:
            # Only test as far as the first static obstacle. A bridge can
            # cover lower terrain and a cave can run underneath it.
            column = water.column_at(data, map_id, x, y)
            if column and column[0] <= z < column[1]:
                return None
            ground = water.ground_at(data, map_id, x, y)
            if ground is not None and z <= ground:
                previous = water.ground_at(data, map_id, *a[:2])
                if previous is not None and a[2] > previous:
                    if z >= a[2] or column:
                        return None
                    return _terrain_contact(data, map_id, origin, launch, start, end)
        if hit is None:
            continue
        if z >= a[2]:
            return None
        floor = collision.first_hit(map_id, (x, y, z + 0.2), (x, y, z - 0.2))
        if floor is None or abs(floor.point[2] - z) > 0.05:
            return None
        return end, hit.point
    return None


class Knockback:
    def __init__(self, play):
        self.play = play
        self.active = False
        self.next_at = 0.0
        self.sequence = 0
        self.last_movement = None

    def _report(self, status, **fields):
        data = {**self.last_movement, **fields, "status": status}
        self.last_movement = data
        emit_data(self.play.w, "knockback_movement", data)

    def _context(self):
        world = self.play.w
        return world.map_id, world.char_guid, self.play.pos_corrected

    def _available(self):
        play, world = self.play, self.play.w
        return (world.pos is not None and world.map_id is not None and world.move_guid in (None, world.char_guid)
                and not play.on_taxi() and not play.extra_move_flags & swimming.SWIMMING
                and not world.on_transport and not play.vehicle and not play.flight.airborne
                and not play.is_dead() and play.pending_worldport is None and play.own_spline is None)

    def receive(self, reader, terrain, encode):
        world = self.play.w
        launch = decode(reader)
        if launch.guid != world.char_guid or not self._available():
            return
        self.active = False
        self.sequence += 1
        self.last_movement = {"sequence": self.sequence, "map_id": world.map_id, "start": world.pos,
                              "horizontal_speed": launch.horizontal, "vertical_speed": launch.vertical,
                              "direction": (launch.cosine, launch.sine)}
        try:
            collision = flight_route.model_data(terrain) if terrain is not None else None
            target = landing(collision, world.map_id, world.pos, launch, terrain.default_data_dir()) if collision else None
        except flight_route.COLLISION_ERRORS:
            target = None
        if target is None:
            self._report("landing_unknown")
            return

        self.origin, self.launch = world.pos, launch
        self.duration, self.destination = target
        self.context = self._context()
        world.send_packet(ACK, encode(
            ACK_FIELDS, launch.guid, *world.pos, world.orientation, movement_flags=0x800,
            timestamp_ms=world._move_ts(), count=launch.counter,
            fall=(0, launch.vertical, launch.sine, launch.cosine, launch.horizontal),
        ))
        self.active = True
        self.started = time.monotonic()
        self.next_at = self.started + min(self.duration, HEARTBEAT)
        self._report("started", expected_landing=self.destination)

    def tick(self):
        if not self.active:
            return
        world = self.play.w
        if self.context != self._context() or not self._available():
            self.active = False
            self._report("interrupted")
            return
        now = time.monotonic()
        if now < self.next_at:
            return
        landed = now >= self.started + self.duration
        elapsed = self.duration if landed else now - self.started
        position = self.destination if landed else self.launch.position(self.origin, elapsed)
        world.move_fall(position, world.orientation, round(elapsed * 1000), self.launch.horizontal,
                        landed=landed, vertical_speed=self.launch.vertical,
                        forced_direction=(self.launch.sine, self.launch.cosine))
        if landed:
            self.active = False
            self.play.pos_corrected += 1
            self._report("landed", position=self.destination)
        else:
            self.next_at = min(now + HEARTBEAT, self.started + self.duration)
