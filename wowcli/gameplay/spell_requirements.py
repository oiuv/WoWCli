"""Build 18414 aura prerequisites, checked against the last visible unit updates."""

import struct
import time


_STATES = {
    1: "defense", 2: "health_below_20_percent", 3: "berserking", 4: "frozen",
    5: "judgement", 7: "hunter_parry", 10: "victory_rush", 12: "faerie_fire",
    13: "health_below_35_percent", 14: "damage_taken", 15: "swiftmend", 16: "deadly_poison",
    17: "enrage", 18: "bleeding", 20: "preparation", 23: "health_above_75_percent",
}

# Base-difficulty effect 262 family masks matched to state checks in this build.
# Keep these pairs available to starter rotations without a local DBC installation.
_OVERRIDES = {5308: (144442, 0), 24275: (31884, 2), 44572: (44544, 0), 111240: (121153, 0)}


def _active(slots, spell, index=None):
    for observed, aura in slots.values():
        if aura["spell_id"] != spell or (index is not None and not aura["effect_mask"] & (1 << index)):
            continue
        duration = aura.get("remaining_ms")
        if duration is None or (time.monotonic() - observed) * 1000 < duration:
            return True
    return False


def state_override(spell, caster_auras):
    pair = _OVERRIDES.get(spell)
    if pair and _active(caster_auras, *pair):
        return pair[0]
    return None


def _observed(combat, obj, kind, key):
    if obj is None:
        return None
    if kind == "state":
        return bool(obj.aura_state & (1 << (key - 1)))
    if _active(combat.auras.get(obj.guid, {}), key):
        return True
    return False if obj.guid in combat.complete_auras else None


def aura_requirements(world, spell, target):
    catalog, play = world.client_catalog, world.play
    try:
        checks = catalog.spell_aura_restrictions(spell)
    except (OSError, ValueError, struct.error):
        return {"status": "unavailable", "checks": []}
    results = []
    for side, kind, key, required in checks:
        obj = play.me() if side == "caster" else target
        observed = _observed(play.combat, obj, kind, key)
        if kind == "state":
            name = _STATES.get(key)
        else:
            name = (catalog.lookup("spell", key) or {}).get("name")
        row = {"unit": side, "guid": str(obj.guid) if obj else None,
               "kind": kind, "id": key, "name": name, "required": required,
               "observed": observed, "met": observed == required if observed is not None else None}
        if kind == "state" and side == "target" and required and observed is False:
            buff = state_override(spell, play.combat.auras.get(world.char_guid, {}))
            if buff:
                row.update(met=True, override_aura_id=buff)
        results.append(row)
    status = "met" if results else "none"
    if any(r["met"] is False for r in results):
        status = "unmet"
    elif any(r["met"] is None for r in results):
        status = "unknown"
    return {"status": status, "checks": results}
