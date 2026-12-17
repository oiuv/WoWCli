"""Melee auto-attacks observed on the current map, separate from selection and damage."""

import math
import time
from dataclasses import dataclass

from wowcli.gameplay import combat_log, targeting
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


COMMANDS = {"attack-state", "attack-confirm", "attack-stop"}
ATTACK_START = 0x1A9E
SWING_ERROR = 0x11E1
CANCEL_COMBAT = 0x0E8B  # Empty personal stop in the native 18414 client.
OPCODES = {ATTACK_START, combat_log.ATTACK_STOP, SWING_ERROR, CANCEL_COMBAT}
ERRORS = ("NOT_IN_RANGE", "BAD_FACING", "DEAD_TARGET", "CANNOT_ATTACK")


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
        self.reset()

    def reset(self):
        self.latest = {}
        self.last_cancel = None
        self.last_error = None
        self.error_at = None

    def take_recent_error(self):
        """The automatic fight loop reacts once, within one second of a warning."""
        observed = self.error_at
        self.error_at = None
        if observed is not None and time.monotonic() - observed < 1.0:
            return self.last_error["code"]
        return None

    def receive(self, world, opcode, reader):
        if opcode == CANCEL_COMBAT:
            # CombatStop and StopAttackFaction send a personal, empty packet.
            # A preceding target-specific stop may already have recorded a death.
            if reader.remaining():
                raise ValueError("invalid combat cancellation")
            actor = world.char_guid
            if not actor:
                # The realm can still send this after logout, at character selection.
                return
            self.last_cancel = (actor, time.monotonic())
            previous = self.latest.get(actor)
            if previous and previous.active:
                self.latest[actor] = Swing(0, False)
            world.play.auto_repeat.forced_stop(world)
            emit_data(world, "attack_cancelled", {"unit_guid": str(actor)})
            return
        if opcode == SWING_ERROR:
            # Player::SendAttackSwingResult sends only two bits, with no target.
            if reader.remaining() != 1:
                raise ValueError("invalid swing error")
            code = reader.read_bits(2)
            self.error_at = time.monotonic()
            self.last_error = {"code": code, "reason": ERRORS[code]}
            emit_data(world, "attack_error", self.last_error)
            return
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
        if self.last_cancel and self.last_cancel[0] == guid:
            self.last_cancel = None
        for actor, swing in list(self.latest.items()):
            if swing.active and swing.target == guid:
                del self.latest[actor]

    def _view(self, guid):
        incoming = sorted(actor for actor, swing in self.latest.items()
                          if swing.active and swing.target == guid)
        cancelled_at = self.last_cancel[1] if self.last_cancel and self.last_cancel[0] == guid else None
        return self.latest.get(guid), incoming, cancelled_at

    def snapshot(self, world, args):
        unit, wait = targeting.watch_args(world, args, "attack-state")
        guid = unit.guid
        before = self._view(guid)
        if wait:
            world.play._wait(lambda: world.play.objs.get(guid) is not unit or self._view(guid) != before,
                             wait, step=0.05)
            if world.play.objs.get(guid) is not unit:
                return {"status": "left_view", "unit_guid": str(guid)}
            if self._view(guid) == before:
                return {"status": "timed_out", "unit_guid": str(guid)}
        swing, incoming, cancelled_at = self._view(guid)
        status = "unobserved"
        if swing:
            status = "attacking" if swing.active else "stopped"
        extra = {}
        if cancelled_at is not None:
            extra["last_cancel_age_ms"] = int((time.monotonic() - cancelled_at) * 1000)
        return {"status": status, "unit_guid": str(guid), **extra,
                "target_guid": str(swing.target) if swing and swing.active else None,
                "stopped_target_guid": str(swing.target) if swing and not swing.active and swing.target else None,
                "target_dead": swing.target_dead if swing else None,
                "attacker_guids": [str(actor) for actor in incoming]}

    def confirm(self, world, args):
        usage = "usage: attack-confirm NAME_OR_GUID [timeout=SECONDS]"
        if not args or len(args) > 2 or (len(args) == 2 and not args[1].startswith("timeout=")):
            raise ValueError(usage)
        timeout = float(args[1].split("=", 1)[1]) if len(args) == 2 else 5.0
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        unit = targeting.visible_unit(world, args[0])
        actor, target = world.char_guid, unit.guid
        if actor == target:
            raise ValueError("choose another unit to attack")
        result = {"target_guid": str(target), "request_sent": False}
        if not unit.alive():
            return dict(result, status="dead_target")
        previous = self.latest.get(actor)
        prior_error = self.last_error
        prior_cancel = self.last_cancel
        log = world.combat_log
        sequence = log.sequence

        def observed():
            nonlocal sequence
            for row in reversed(log.events):
                if row["sequence"] <= sequence:
                    break
                if (row.get("method") == "melee" and row["source_guid"] == str(actor)
                        and row["target_guid"] == str(target)):
                    result.update(status="hit" if row["amount"] > 0 else "no_damage", swing=row)
                    return True
            sequence = log.sequence
            if self.last_error is not prior_error:
                result.update(status="swing_error", error=self.last_error)
                return True
            if world.play.objs.get(target) is not unit:
                result.update(status="left_view")
                return True
            if self.last_cancel is not None and self.last_cancel is not prior_cancel:
                result.update(status="cancelled")
                return True
            current = self.latest.get(actor)
            if current is not None and current is not previous and not current.active and current.target in (0, target):
                result.update(status="stopped", target_dead=current.target_dead)
                return True
            return False

        if not (previous and previous.active and previous.target == target):
            world.attack(target)
            result["request_sent"] = True
        if not world.play._wait(observed, timeout, step=0.05):
            result["status"] = "unconfirmed"
        return result

    def stop(self, world, args):
        if not args:
            world.attack_stop()
            return
        if len(args) != 1 or not args[0].startswith("wait="):
            raise ValueError("usage: attack-stop [wait=SECONDS]")
        timeout = float(args[0].split("=", 1)[1])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("wait must be finite and positive")
        actor = world.char_guid
        previous = self.latest.get(actor)
        expected = previous.target if previous and previous.active else None
        result = {"status": "unconfirmed", "request_sent": True,
                  "target_guid": str(expected) if expected else None, "target_dead": None}

        def stopped():
            swing = self.latest.get(actor)
            if swing is None or swing is previous or swing.active:
                return False
            if expected and swing.target != expected:
                return False
            result.update(status="stopped", target_guid=str(swing.target) if swing.target else None,
                          target_dead=swing.target_dead)
            return True

        world.attack_stop()
        world.play._wait(stopped, timeout, step=0.05)
        emit_data(world, "attack_stop_result", result)

    def execute(self, world, verb, args):
        if verb == "attack-confirm":
            emit_data(world, "attack_result", self.confirm(world, args))
        elif verb == "attack-stop":
            self.stop(world, args)
        else:
            emit_data(world, "attack_state", self.snapshot(world, args))
