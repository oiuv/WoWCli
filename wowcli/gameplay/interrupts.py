"""Try one direct interrupt and match it to the realm's interrupt log."""

import math
import struct

from wowcli.gameplay import targeting, unit_casts
from wowcli.session import emit_data


COMMANDS = {"interrupts", "interrupt"}
USAGE = "usage: interrupt SPELL_ID NAME_OR_GUID [if-spell=ID] [wait=SECONDS]"


def _arguments(args):
    if len(args) < 2:
        raise ValueError(USAGE)
    ability = int(args[0])
    expected = timeout = None
    for arg in args[2:]:
        if arg.startswith("if-spell=") and expected is None:
            expected = int(arg.split("=", 1)[1])
        elif arg.startswith("wait=") and timeout is None:
            timeout = float(arg.split("=", 1)[1])
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError(USAGE)
        else:
            raise ValueError(USAGE)
    if not 0 < ability <= 0xFFFFFFFF or (expected is not None and not 0 < expected <= 0xFFFFFFFF):
        raise ValueError(USAGE)
    return ability, args[1], expected, timeout


def _learned(world):
    if not world.play.spellbook_seen:
        raise ValueError("the spellbook has not arrived")
    try:
        return world.play.known_spells.intersection(world.client_catalog.direct_interrupt_spells)
    except (OSError, struct.error) as exc:
        raise ValueError(f"interrupt data unavailable: {exc}") from exc


def _cooldown(world, ability):
    return world.play.combat.blocking_cooldown(world.char_guid, spell_id=ability)


def _describe(world, ability):
    try:
        spell = world.client_catalog.lookup("spell", ability)
    except (OSError, ValueError, struct.error):
        spell = None
    timers = world.play.combat.cooldown_snapshot(world.char_guid, spell_id=ability)
    return {"spell_id": ability, "name": spell["name"] if spell else None,
            "cooldown": next(iter(timers["observed"]), None),
            "estimated_cooldown": next(iter(timers["estimated_spells"]), None)}


class Interrupts:
    def __init__(self):
        self.pending = None
        self.reply = None

    def observe(self, event):
        if self.pending and (event["caster_guid"], event["target_guid"], event["spell_id"]) == self.pending:
            self.reply = event

    def attempt(self, world, args, channel_spell):
        ability, token, expected, timeout = _arguments(args)
        if ability not in _learned(world):
            raise ValueError("choose a learned direct interrupt from interrupts")
        unit = targeting.visible_unit(world, token)
        if unit.guid == world.char_guid:
            raise ValueError("use cast-stop to stop your own spell")
        result = {"spell_id": ability, "target_guid": str(unit.guid), "request_sent": False}
        active, status = unit_casts.watch(world, unit, channel_spell, timeout)
        if status:
            return dict(result, status=status)
        observed = active if isinstance(active, int) else active.spell_id
        result["observed_spell_id"] = observed
        if expected is not None and observed != expected:
            return dict(result, status="different_spell", expected_spell_id=expected)
        cooldown = _cooldown(world, ability)
        if cooldown:
            return dict(result, status="cooldown", cooldown=cooldown)

        self.pending = (str(world.char_guid), str(unit.guid), ability)
        self.reply = None
        try:
            cast = world.casts.run(world, ability, unit.guid, 3.0)
            result.update(request_sent=True, cast=cast)
            if cast["status"] == "rejected":
                return dict(result, status="rejected")
            if any(m["guid"] == str(unit.guid) for m in cast.get("misses", [])):
                return dict(result, status="missed")
            if self.reply is None and cast["status"] == "executed":
                world.play._wait(lambda: self.reply is not None, 1.5, step=0.05)
            if self.reply is None:
                return dict(result, status="unconfirmed")
            status = "interrupted" if self.reply["interrupted_spell_id"] == observed else "interrupted_other_spell"
            return dict(result, status=status, interrupt=self.reply)
        finally:
            self.pending = self.reply = None

    def execute(self, world, verb, args, channel_spell):
        if verb == "interrupts":
            if args:
                raise ValueError("usage: interrupts")
            rows = [_describe(world, spell) for spell in sorted(_learned(world))]
            emit_data(world, "interrupts", {"spells": rows})
        else:
            emit_data(world, "interrupt_result", self.attempt(world, args, channel_spell))
