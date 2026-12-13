"""Movement effects assigned to the local player by the realm."""

from collections import deque

from wowcli.gameplay import movement_effect_packets as packets
from wowcli.gameplay import movement_root
from wowcli.gameplay.death_recovery import WATER_WALKING
from wowcli.packet import PacketGuid
from wowcli.session import emit_data, recent_events


SLOW_FALL, HOVER = 0x08000000, 0x10000000
MASK = WATER_WALKING | SLOW_FALL | HOVER
NAMES = {WATER_WALKING: "water_walking", SLOW_FALL: "slow_fall", HOVER: "hover"}
ACKS = {WATER_WALKING: (0x10F2, packets.WATER_WALK_ACK_FIELDS),
        SLOW_FALL: (0x08D0, packets.FEATHER_FALL_ACK_FIELDS),
        HOVER: (0x0858, packets.HOVER_ACK_FIELDS)}
# Flag, enabled, GUID mask, byte order before and after the movement counter.
UPDATES = {
    0x1F9A: (WATER_WALKING, True, (2, 0, 4, 5, 3, 7, 1, 6), (4, 7, 0, 1, 6, 2, 3, 5), ()),
    0x086A: (WATER_WALKING, False, (0, 7, 3, 1, 6, 5, 2, 4), (7, 6, 4, 3, 2, 0, 1), (5,)),
    0x0C60: (SLOW_FALL, True, (4, 1, 7, 3, 0, 5, 2, 6), (), (1, 0, 5, 4, 6, 3, 2, 7)),
    0x08E0: (SLOW_FALL, False, (3, 1, 6, 0, 4, 7, 2, 5), (3, 2), (1, 5, 4, 7, 0, 6)),
    0x1802: (HOVER, True, (7, 1, 0, 4, 2, 5, 6, 3), (1, 6), (2, 4, 3, 5, 0, 7)),
    0x02D3: (HOVER, False, (3, 5, 6, 0, 1, 2, 7, 4), (6, 4, 5, 3, 2, 1, 0), (7,)),
}


class MovementEffects:
    def __init__(self):
        self.flags = self.known = 0
        self.pending = []
        self.history = deque(maxlen=50)

    def observe_self(self, movement):
        self.flags = movement.get("mflags", 0) & MASK
        self.known = MASK

    def snapshot(self):
        return {name: bool(self.flags & flag) if self.known & flag else None for flag, name in NAMES.items()}

    def receive(self, world, opcode, reader):
        flag, enabled, masks, before, after = UPDATES[opcode]
        guid = PacketGuid()
        guid.masks(reader, masks)
        guid.seqs(reader, before)
        counter = reader.read_u32()
        guid.seqs(reader, after)
        if reader.remaining() or not guid.value():
            raise ValueError("invalid movement effect packet")
        if guid.value() != world.char_guid:
            return
        self.flags = self.flags | flag if enabled else self.flags & ~flag
        self.known |= flag
        self.pending.append((flag, counter, self.flags))
        event = {"effect": NAMES[flag], "enabled": enabled, "counter": counter, "map_id": world.map_id}
        self.history.append(event)
        emit_data(world, "movement_effect", event)

    def acknowledge(self, world):
        if world.pos is None or world.play.pending_worldport is not None:
            return
        base = world.play.flight.flags | (movement_root.FLAG if world.play.rooted else 0)
        for flag, counter, effects in self.pending:
            opcode, fields = ACKS[flag]
            world.flight_packet(opcode, fields, flags=base | effects, count=counter)
        self.pending.clear()

    def execute(self, world, args):
        emit_data(world, "movement_effects", dict(self.snapshot(), rooted=world.play.rooted,
                  recent=recent_events(self.history, "movement-effects", args)))
