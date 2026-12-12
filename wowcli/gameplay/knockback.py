"""Player-side knockback movement against an arena's extracted static collision."""

from dataclasses import dataclass
import math
import time

from wowcli.gameplay import flight_route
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


def landing(collision, map_id, origin, launch):
    """Stop at the first descending contact with a floor, never at a wall or ceiling."""
    for frame in range(1, 81):
        # Overlap the rays since first_hit excludes the first 0.02 yards.
        end = frame * 0.05
        start = max(0.0, end - 0.055)
        a, b = launch.position(origin, start), launch.position(origin, end)
        hit = collision.first_hit(map_id, a, b)
        if hit is None:
            continue
        if b[2] >= a[2]:
            return None
        x, y, z = hit.point
        floor = collision.first_hit(map_id, (x, y, z + 0.2), (x, y, z - 0.2))
        if floor is None or abs(floor.point[2] - z) > 0.05:
            return None
        fraction = math.dist(a, hit.point) / math.dist(a, b)
        return start + (end - start) * fraction, hit.point
    return None


class Knockback:
    def __init__(self, play):
        self.play = play
        self.active = False
        self.next_at = 0.0

    def _context(self):
        world = self.play.w
        return world.map_id, world.char_guid, self.play.pos_corrected

    def _available(self):
        play, world = self.play, self.play.w
        return (world.pos is not None and world.move_guid in (None, world.char_guid)
                and not world.on_transport and not play.vehicle and not play.flight.airborne
                and not play.is_dead() and play.pending_worldport is None and play.own_spline is None)

    def receive(self, reader, terrain, encode):
        world = self.play.w
        launch = decode(reader)
        if launch.guid != world.char_guid or not self._available():
            return
        self.active = False
        try:
            collision = flight_route.model_data(terrain) if terrain is not None else None
            target = landing(collision, world.map_id, world.pos, launch) if collision else None
        except flight_route.COLLISION_ERRORS:
            target = None
        if target is None:
            emit_data(world, "knockback_movement", {"map_id": world.map_id, "status": "landing_unknown"})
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
        emit_data(world, "knockback_movement", {"map_id": world.map_id, "status": "started",
                                                "start": self.origin, "expected_landing": self.destination})

    def tick(self):
        if not self.active:
            return
        world = self.play.w
        if self.context != self._context() or not self._available():
            self.active = False
            emit_data(world, "knockback_movement", {"map_id": self.context[0], "status": "interrupted"})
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
            emit_data(world, "knockback_movement", {"map_id": world.map_id, "status": "landed",
                                                    "position": self.destination})
        else:
            self.next_at = min(now + HEARTBEAT, self.started + self.duration)
