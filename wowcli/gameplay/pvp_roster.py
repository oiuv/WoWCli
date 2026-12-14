"""Arena preparation snapshots and same-team match notifications for build 18414."""

import struct
from collections import deque

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


ARENA_SPECS = 0x00BE
TEAM_CHANGES = {
    0x1E2F: ("joined", (7, 1, 0, 4, 2, 5, 6, 3), (0, 3, 7, 5, 2, 6, 4, 1)),
    0x0206: ("left", (3, 5, 6, 0, 1, 2, 7, 4), (0, 6, 5, 7, 2, 1, 3, 4)),
}
REPLIES = {ARENA_SPECS, *TEAM_CHANGES}


def _opponents(reader):
    count = reader.read_bits(21)
    if count > 5:
        raise ValueError("too many arena opponents")
    guids = [PacketGuid() for _ in range(count)]
    for guid in guids:
        guid.masks(reader, (7, 1, 2, 0, 6, 5, 4, 3))
    specs = {}
    for guid in guids:
        guid.seqs(reader, (0, 7))
        specialization = reader.read_u32()
        guid.seqs(reader, (2, 5, 3, 6, 1, 4))
        player = guid.value()
        if not player or player in specs:
            raise ValueError("invalid or duplicate arena opponent")
        specs[player] = specialization
    if reader.remaining():
        raise ValueError("unexpected arena opponent trailer")
    return specs


def _describe(world, guid, spec):
    profile = None
    if spec:
        try:
            profile = world.client_catalog.specialization_profile(spec)
        except (OSError, ValueError, struct.error):
            pass
    return {"guid": str(guid), "specialization_id": spec or None,
            "specialization_name": profile["name"] if profile else None,
            "class_id": profile["class_id"] if profile else None,
            "role": profile["role"] if profile else None}


class MatchRoster:
    def __init__(self):
        self.opponents = None
        self.changes = deque(maxlen=16)

    def receive(self, world, mode, opcode, reader):
        if opcode == ARENA_SPECS:
            if mode != "arena":
                return
            # Each arrival can send a new snapshot of the other side.
            opponents = [_describe(world, guid, spec) for guid, spec in _opponents(reader).items()]
            if opponents != self.opponents:
                self.opponents = opponents
                result = {"map_id": world.map_id, "opponents": opponents}
                world.events.append(("pvp_arena_opponents", result))
                emit_data(world, "pvp_arena_opponents", result)
        elif mode in ("battleground", "arena"):
            change, mask, order = TEAM_CHANGES[opcode]
            guid = PacketGuid()
            guid.masks(reader, mask)
            guid.seqs(reader, order)
            if not guid.value() or reader.remaining():
                raise ValueError("invalid teammate notification")
            row = {"map_id": world.map_id, "change": change, "guid": str(guid.value())}
            self.changes.append(row)
            world.events.append(("pvp_team_change", row))
            emit_data(world, "pvp_team_change", row)
