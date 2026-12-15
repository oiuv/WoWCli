"""Try one direct interrupt and match it to the realm's interrupt log."""

import math
import struct
from contextlib import contextmanager

from wowcli.gameplay import spell_info, targeting, unit_casts
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


COMMANDS = {"interrupts", "interrupt"}
DEFAULT_WAIT = 8.0
CAST_TIMEOUT = 3.0
LOG_TIMEOUT = 1.5
USAGE = ("usage: interrupt SPELL_ID|auto NAME_OR_GUID "
         "[if-spell=ID|next-spell=ID[,ID...]] [wait=SECONDS]")


def _spell_id(value):
    if not value.isdecimal() or not 0 < int(value) <= 0xFFFFFFFF:
        raise ValueError(USAGE)
    return int(value)


def _arguments(args):
    if len(args) < 2:
        raise ValueError(USAGE)
    ability = None if args[0] == "auto" else _spell_id(args[0])
    expected = next_spells = timeout = None
    for arg in args[2:]:
        key, _, value = arg.partition("=")
        if key == "if-spell" and expected is None and next_spells is None:
            expected = _spell_id(value)
        elif key == "next-spell" and next_spells is None and expected is None:
            next_spells = tuple(dict.fromkeys(_spell_id(piece) for piece in value.split(",")))
        elif key == "wait" and timeout is None:
            timeout = float(value)
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError(USAGE)
        else:
            raise ValueError(USAGE)
    if next_spells is not None and timeout is None:
        timeout = DEFAULT_WAIT
    return ability, args[1], expected, next_spells, timeout


def _learned(world):
    if not world.play.spellbook_seen:
        raise ValueError("the spellbook has not arrived")
    try:
        return world.play.known_spells.intersection(world.client_catalog.direct_interrupt_spells)
    except (OSError, struct.error) as exc:
        raise ValueError(f"interrupt data unavailable: {exc}") from exc


def _describe(world, ability):
    try:
        spell = world.client_catalog.lookup("spell", ability)
    except (OSError, ValueError, struct.error):
        spell = None
    timers = world.play.combat.cooldown_snapshot(world.char_guid, spell_id=ability)
    return {"spell_id": ability, "name": spell["name"] if spell else None,
            "cooldown": next(iter(timers["observed"]), None),
            "estimated_cooldown": next(iter(timers["estimated_spells"]), None)}


def _availability(world, ability, unit):
    override = spell_override(world, ability)
    effective = override["spell_id"] if override else ability
    cooldown = world.play.combat.blocking_cooldown(world.char_guid, spell_id=effective,
                                                   catalog=world.client_catalog, include_spell_estimates=True)
    bounds = None
    me, position = world.play.me(), unit.position()
    if me is not None and world.pos is not None and position is not None:
        try:
            details = world.client_catalog.spell_details(effective)
            limits = details.get("range") if isinstance(details, dict) else None
        except (OSError, ValueError, struct.error):
            limits = None
        if limits is not None:
            bounds = spell_info.range_bounds(math.dist(world.pos, position), me.combat_reach + unit.combat_reach,
                                             limits["type"], limits["hostile"], unit.entry)
    status = "cooldown" if cooldown else "out_of_range" if bounds and bounds["status"] != "in_range" else "ready"
    return {"spell_id": ability, "effective_spell_id": effective, "status": status,
            "nominal_range": bounds, "cooldown": cooldown}


def _spell_of(activity):
    return activity if isinstance(activity, int) else activity.spell_id


class Interrupts:
    def __init__(self):
        self.pending = None
        self.reply = None
        self.recording = None

    def observe(self, event):
        if self.pending and (event["caster_guid"], event["target_guid"], event["spell_id"]) == self.pending:
            self.reply = event
        if self.recording is not None:
            caster, target, spells, events = self.recording
            if event["caster_guid"] == caster and event["target_guid"] == target and event["spell_id"] in spells:
                events.append(event)

    @contextmanager
    def record_cast(self, caster, spells, target):
        events = []
        self.recording = (str(caster), str(target), spells, events)
        try:
            yield events
        finally:
            self.recording = None

    def attempt(self, world, args, channel_spell):
        ability, token, expected, next_spells, timeout = _arguments(args)
        learned = _learned(world)
        if ability is not None and ability not in learned:
            raise ValueError("choose a learned direct interrupt from interrupts")
        unit = targeting.visible_unit(world, token)
        play, caster, map_id = world.play, world.char_guid, world.map_id
        if unit.guid == caster:
            raise ValueError("use cast-stop to stop your own spell")
        result = {"spell_id": ability, "target_guid": str(unit.guid), "request_sent": False}
        if not learned:
            return dict(result, status="no_learned_interrupt")

        def same_session():
            return world.play is play and world.char_guid == caster and world.map_id == map_id

        ignored = {}

        def eligible(activity):
            spell = _spell_of(activity)
            if spell in next_spells:
                return True
            ignored[spell] = None
            return False

        active, status = unit_casts.watch(world, unit, channel_spell, timeout,
                                         match=eligible if next_spells is not None else None)
        if next_spells is not None:
            result.update(expected_spell_ids=list(next_spells), ignored_spell_ids=list(ignored))
        if status:
            return dict(result, status=status)
        if not same_session():
            return dict(result, status="session_changed")
        observed = _spell_of(active)
        result["observed_spell_id"] = observed
        if expected is not None and observed != expected:
            return dict(result, status="different_spell", expected_spell_id=expected)

        if ability is None:
            candidates = [_availability(world, spell, unit) for spell in sorted(learned)]
            result["candidates"] = candidates
            ready = [row for row in candidates if row["status"] == "ready"]
            if not ready:
                return dict(result, status="no_ready_interrupt")
            chosen = min(ready, key=lambda row: row["nominal_range"] is None)
            ability = chosen["spell_id"]
        else:
            chosen = _availability(world, ability, unit)
            if chosen["cooldown"]:
                return dict(result, status="cooldown", cooldown=chosen["cooldown"])
        effective = chosen["effective_spell_id"]
        result.update(spell_id=ability, effective_spell_id=effective, nominal_range=chosen["nominal_range"])

        self.pending = (str(caster), str(unit.guid), effective)
        self.reply = None
        try:
            cast = world.casts.run(world, ability, unit.guid, CAST_TIMEOUT)
            result.update(request_sent=True, cast=cast)
            if not same_session():
                return dict(result, status="session_changed")
            if cast["status"] == "rejected":
                return dict(result, status="rejected")
            if any(m["guid"] == str(unit.guid) for m in cast.get("misses", [])):
                return dict(result, status="missed")
            if self.reply is None and cast["status"] == "executed":
                play._wait(lambda: self.reply is not None or not same_session(), LOG_TIMEOUT, step=0.05)
            if not same_session():
                return dict(result, status="session_changed")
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
