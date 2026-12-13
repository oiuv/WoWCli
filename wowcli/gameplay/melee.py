"""Melee auto-attacks observed on the current map, separate from selection and damage."""

import math
from dataclasses import dataclass

from wowcli.gameplay import combat_log, targeting
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


ATTACK_START = 0x1A9E
OPCODES = {ATTACK_START, combat_log.ATTACK_STOP}


def decode_start(reader):
    # Unit::SendMeleeAttackStart names GetGUID() "victimGuid" in build 18414.
    # Use the actual source and destination here.
    source, target = PacketGuid(), PacketGuid()
    source.masks(reader, (7,))
    target.masks(reader, (7, 3))
    source.masks(reader, (3, 5))
    target.masks(reader, (4, 1))
    for i, j in zip((4, 6, 2, 1), (0, 5, 6, 2)):
        source.masks(reader, (i,))
        target.masks(reader, (j,))
    source.masks(reader, (0,))
    target.seqs(reader, (5, 0))
    source.seqs(reader, (5,))
    target.seqs(reader, (4, 6))
    source.seqs(reader, (6, 1, 0))
    target.seqs(reader, (7,))
    source.seqs(reader, (4,))
    target.seqs(reader, (2,))
    source.seqs(reader, (3, 7, 2))
    target.seqs(reader, (3, 1))
    actor, victim = source.value(), target.value()
    if reader.remaining() or not actor or not victim or actor == victim:
        raise ValueError("invalid attack start")
    return actor, victim


@dataclass(frozen=True)
class Swing:
    target: int
    active: bool
    target_dead: bool | None = None


class Melee:
    def __init__(self):
        self.latest = {}

    def receive(self, world, opcode, reader):
        visible = world.play.objs
        if opcode == ATTACK_START:
            actor, target = decode_start(reader)
            if actor in visible and target in visible:
                self.latest[actor] = Swing(target, True)
            else:
                self.latest.pop(actor, None)
        else:
            actor, target, dead = combat_log.receive_attack_stop(world, reader)
            previous = self.latest.get(actor)
            # A rejected attempt on a different target does not end the old swing.
            if previous and previous.active and target and target != previous.target:
                return
            if actor in visible:
                self.latest[actor] = Swing(target, False, dead if target else None)

    def forget(self, guid):
        self.latest.pop(guid, None)
        for actor, swing in list(self.latest.items()):
            if swing.active and swing.target == guid:
                del self.latest[actor]

    def _view(self, guid):
        incoming = sorted(actor for actor, swing in self.latest.items()
                          if swing.active and swing.target == guid)
        return self.latest.get(guid), incoming

    def snapshot(self, world, args):
        wait = None
        if args and args[-1].startswith("wait="):
            wait = float(args[-1].split("=", 1)[1])
            if not math.isfinite(wait) or wait <= 0:
                raise ValueError("wait must be finite and positive")
            args = args[:-1]
        if len(args) > 1 or (args and "=" in args[0]):
            raise ValueError("usage: attack-state [NAME_OR_GUID] [wait=SECONDS]")
        unit = targeting.visible_unit(world, args[0] if args else None)
        guid = unit.guid
        before = self._view(guid)
        if wait:
            world.play._wait(lambda: world.play.objs.get(guid) is not unit or self._view(guid) != before,
                             wait, step=0.05)
            if world.play.objs.get(guid) is not unit:
                return {"status": "left_view", "unit_guid": str(guid)}
            if self._view(guid) == before:
                return {"status": "timed_out", "unit_guid": str(guid)}
        swing, incoming = self._view(guid)
        status = "unobserved"
        if swing:
            status = "attacking" if swing.active else "stopped"
        return {"status": status, "unit_guid": str(guid),
                "target_guid": str(swing.target) if swing and swing.active else None,
                "stopped_target_guid": str(swing.target) if swing and not swing.active and swing.target else None,
                "target_dead": swing.target_dead if swing else None,
                "attacker_guids": [str(actor) for actor in incoming]}

    def execute(self, world, args):
        emit_data(world, "attack_state", self.snapshot(world, args))
