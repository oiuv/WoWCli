"""Observe the realm's continuous movement force on the controlled character."""

import math
import time

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


APPLY, REMOVE = 0x1DBE, 0x0341
UPDATES = {APPLY, REMOVE}
USAGE = "usage: movement-force [wait=SECONDS|wait-gone=SECONDS]"


def decode(opcode, reader):
    # Player::SendApplyMovementForce, build 18414. The source is a point,
    # not a destination or an authoritative position update.
    mover = PacketGuid()
    if opcode == APPLY:
        mover.masks(reader, (2, 3))
        kind = reader.read_bits(2)
        mover.masks(reader, (7, 5, 0, 1, 6, 4))
        mover.seqs(reader, (6,))
        y = reader.read_f32()
        mover.seqs(reader, (4,))
        z = reader.read_f32()
        counter, force_id = reader.read_u32(), reader.read_u32()
        mover.seqs(reader, (5,))
        strength = reader.read_f32()
        mover.seqs(reader, (0, 7, 1, 3, 2))
        reader.read_u32()  # Reserved on this realm.
        x = reader.read_f32()
        if not all(math.isfinite(v) for v in (x, y, z, strength)):
            raise ValueError("invalid movement force coordinates or strength")
        fields = {"type": kind, "source": (x, y, z), "strength": strength}
    elif opcode == REMOVE:
        mover.masks(reader, (1, 2, 4, 7, 6, 0, 5, 3))
        mover.seqs(reader, (4, 7, 0))
        counter = reader.read_u32()
        mover.seqs(reader, (1, 3, 5))
        force_id = reader.read_u32()
        mover.seqs(reader, (6, 2))
        fields = {}
    else:
        raise ValueError("unknown movement force opcode")
    if not mover.value() or reader.remaining():
        raise ValueError("invalid movement force packet")
    return mover.value(), dict(fields, counter=counter, force_id=force_id)


class MovementForce:
    """The realm allows one outstanding force per player."""

    def __init__(self):
        self.active = None
        self.removal = None
        self.received = None

    def receive(self, world, opcode, reader):
        guid, data = decode(opcode, reader)
        if guid != world.char_guid:
            return
        if opcode == APPLY:
            self.active, self.removal = data, None
        else:
            if self.active and data["force_id"] != self.active["force_id"]:
                return
            self.active, self.removal = None, data
        self.received = time.monotonic()
        emit_data(world, "movement_force_update", self.snapshot(world))

    def snapshot(self, world):
        status = "active" if self.active else "removed" if self.removal else "not_observed"
        age = int((time.monotonic() - self.received) * 1000) if self.received is not None else None
        return {"status": status, "map_id": world.map_id, "force": self.active,
                "removal": self.removal, "age_ms": age}

    def query(self, world, args):
        if not args:
            return self.snapshot(world)
        if len(args) != 1 or not args[0].startswith(("wait=", "wait-gone=")):
            raise ValueError(USAGE)
        timeout = float(args[0].partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(USAGE)
        gone = args[0].startswith("wait-gone=")

        def ready():
            return world.play.movement_force is not self or (self.removal if gone else self.active) is not None

        world.play._wait(ready, timeout)
        if world.play.movement_force is not self:
            return {"status": "map_changed", "force": None}
        result = self.snapshot(world)
        if not ready():
            result["status"] = "timed_out"
        return result
