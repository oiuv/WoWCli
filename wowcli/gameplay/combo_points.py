"""Combo points belong to the reported target, independent of selection."""

from collections import deque

from wowcli.packet import PacketGuid
from wowcli.session import emit_data, recent_events


PLAYER, MOVER = 0x082F, 0x1206


def decode(opcode, reader, character):
    target = PacketGuid()
    if opcode == PLAYER:
        target.masks(reader, (0, 5, 6, 3, 7, 4, 1, 2))
        target.seqs(reader, (5, 6, 4, 7, 3, 0))
        points = reader.read_u8()
        target.seqs(reader, (2, 1))
        source = character
    else:
        mover = PacketGuid()
        mover.masks(reader, (1, 7))
        target.masks(reader, (6, 3, 7))
        mover.masks(reader, (3, 4))
        target.masks(reader, (0, 4))
        mover.masks(reader, (0,))
        target.masks(reader, (5,))
        mover.masks(reader, (2, 5, 6))
        target.masks(reader, (1, 2))
        target.seqs(reader, (5, 4))
        mover.seqs(reader, (3, 0, 5))
        target.seqs(reader, (0,))
        mover.seqs(reader, (2,))
        target.seqs(reader, (1, 7, 6, 2))
        mover.seqs(reader, (1, 6))
        points = reader.read_u8()
        mover.seqs(reader, (4, 7))
        target.seqs(reader, (3,))
        source = mover.value()
    if not target.value() or not source or reader.remaining():
        raise ValueError("invalid combo point update")
    return source, target.value(), points


class ComboPoints:
    def __init__(self):
        self.latest = None
        self.history = deque(maxlen=50)

    def receive(self, world, opcode, reader):
        source, target, points = decode(opcode, reader, world.char_guid)
        self.latest = source, target, points
        event = {"source_guid": str(source), "target_guid": str(target), "points": points,
                 "source": "player" if opcode == PLAYER else "controlled"}
        self.history.append(event)
        emit_data(world, "combo_point_update", event)

    def forget(self, guid):
        if self.latest and guid in self.latest[:2]:
            self.latest = None

    def points_for(self, source, target):
        """A different unit's points cannot pay for a finisher on this target."""
        if self.latest and self.latest[:2] == (source, target):
            return self.latest[2]
        return 0

    def snapshot(self, world):
        mover = world._mguid()
        if self.latest is None or self.latest[0] != mover:
            return {"status": "not_observed", "source_guid": str(mover), "target_guid": None, "points": None}
        source, target, points = self.latest
        return {"status": "observed" if points else "cleared", "source_guid": str(source),
                "target_guid": str(target) if points else None, "points": points}

    def execute(self, world, args):
        recent = recent_events(self.history, "combo-points", args)
        emit_data(world, "combo_points", dict(self.snapshot(world), recent=recent))
