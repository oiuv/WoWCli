"""Observe the rogue's two poison categories and confirm their effects."""

import math
from dataclasses import dataclass
from time import monotonic

from wowcli.gameplay import auras, targeting
from wowcli.session import emit_data


@dataclass(frozen=True)
class Poison:
    spell: int
    name: str
    category: str
    effects: tuple[int, ...]


POISONS = {
    "deadly": Poison(2823, "Deadly Poison", "lethal", (2818, 113780)),
    "wound": Poison(8679, "Wound Poison", "lethal", (8680,)),
    "crippling": Poison(3408, "Crippling Poison", "nonlethal", (3409,)),
    "mind-numbing": Poison(5761, "Mind-numbing Poison", "nonlethal", (5760,)),
    "leeching": Poison(108211, "Leeching Poison", "nonlethal", (112961,)),
    "paralytic": Poison(108215, "Paralytic Poison", "nonlethal", (113952, 113953)),
}
EFFECTS = {spell: key for key, poison in POISONS.items() for spell in poison.effects}
USAGE = ("usage: rogue-poisons [apply deadly|wound|crippling|mind-numbing|leeching|paralytic "
         "[preview=1] [timeout=SECONDS] | effects TARGET [wait=SECONDS]]")


def _active(world, spells, guid):
    slots = world.play.combat.auras.get(guid, {})
    return {key: current for spell, key in spells.items()
            if (current := auras.observed_aura(slots, spell, world.char_guid)) is not None
            and auras.reported_aura(current)["remaining_ms"] != 0}


def _coatings(world):
    return _active(world, {poison.spell: key for key, poison in POISONS.items()}, world.char_guid)


def _report(coatings):
    return {key: auras.reported_aura(value) for key, value in coatings.items()}


def _slots(world, coatings=None):
    active = _report(_coatings(world) if coatings is None else coatings)
    return {category: [{"key": key, "spell_id": poison.spell, "name": poison.name,
                        "known": (poison.spell in world.play.known_spells) if world.play.spellbook_seen else None,
                        "aura": active.get(key)}
                       for key, poison in POISONS.items() if poison.category == category]
            for category in ("lethal", "nonlethal")}


def _apply(world, key, preview, timeout):
    player, caster, map_id = world.play, world.char_guid, world.map_id
    poison = POISONS[key]
    before = _coatings(world)
    replaces = [other for other in before if other != key and POISONS[other].category == poison.category]
    result = {"poison": key, "spell_id": poison.spell, "category": poison.category,
              "preview": preview, "request_sent": False, "replaces": replaces, **_slots(world, before)}
    if player.me() is None or player.is_dead() or player.pending_worldport is not None or player.on_taxi():
        return dict(result, status="unavailable")
    if poison.spell not in player.known_spells:
        return dict(result, status="spell_not_learned" if player.spellbook_seen else "spellbook_unavailable")
    if player.cast_control.active is not None:
        return dict(result, status="busy_casting")
    cooldown = player.combat.blocking_cooldown(caster, spell_id=poison.spell, catalog=world.client_catalog)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_session():
        return world.play is player and world.char_guid == caster and world.map_id == map_id

    deadline = monotonic() + timeout
    cast = world.casts.run(world, poison.spell, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    after = {}
    change = None

    def observed():
        nonlocal after, change
        if not same_session():
            return True
        after = _coatings(world)
        change = auras.observed_change(before.get(key), after.get(key))
        return bool(change) and len([other for other in after if POISONS[other].category == poison.category]) == 1

    confirmed = player._wait(observed, max(0.0, deadline - monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    result.update(_slots(world, after), replaced=[other for other in replaces if other not in after])
    if not confirmed:
        return dict(result, status="replacement_unconfirmed" if change else "aura_unconfirmed")
    return dict(result, status=change)


def _target_effects(world, token, wait):
    player, caster, map_id = world.play, world.char_guid, world.map_id
    unit = targeting.visible_unit(world, token)
    guid = unit.guid
    effects = {spell: spell for spell in EFFECTS}
    before = _active(world, effects, guid)
    mark = world.combat_log.sequence if wait is not None else 0
    current, events = {}, []

    def observed():
        nonlocal current, events
        if world.play is not player or world.char_guid != caster or world.map_id != map_id:
            return True
        if player.objs.get(guid) is not unit:
            return True
        current = _active(world, effects, guid)
        events = [dict(row, poison=EFFECTS[row["spell_id"]]) for row in world.combat_log.events
                  if row["sequence"] > mark and row["type"] in ("damage", "miss")
                  and row.get("spell_id") in EFFECTS and row["source_guid"] == str(caster)
                  and row["target_guid"] == str(guid)]
        return bool(events) or any(auras.observed_change(before.get(spell), effect)
                                   for spell, effect in current.items())

    timed_out = not player._wait(observed, wait, step=0.05) if wait is not None else False
    if world.play is not player or world.char_guid != caster or world.map_id != map_id:
        status = "session_changed"
    elif player.objs.get(guid) is not unit:
        status = "target_left_view"
    else:
        observed()
        status = "timed_out" if timed_out else "observed"
    return {"status": status, "target_guid": str(guid), "target_entry": unit.entry or None,
            "auras": [dict(auras.reported_aura(aura), poison=EFFECTS[spell]) for spell, aura in current.items()],
            "events": events[-20:]}


def execute(world, args, positional, options):
    if not args:
        emit_data(world, "rogue_poisons", {"status": "observed", **_slots(world)})
        return
    if len(positional) != 2 or len(args) != len(positional) + len(options):
        raise ValueError(USAGE)
    action, target = positional
    if action == "apply":
        if target not in POISONS or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1":
            raise ValueError(USAGE)
        timeout = float(options.get("timeout", 8))
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
        result = _apply(world, target, "preview" in options, timeout)
    elif action == "effects" and options.keys() <= {"wait"}:
        wait = float(options["wait"]) if "wait" in options else None
        if wait is not None and (not math.isfinite(wait) or wait <= 0):
            raise ValueError("wait must be finite and positive")
        result = _target_effects(world, target, wait)
    else:
        raise ValueError(USAGE)
    emit_data(world, "rogue_poisons", result)
