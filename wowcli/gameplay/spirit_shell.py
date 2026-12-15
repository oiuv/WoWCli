"""Identify server-confirmed Spirit Shell conversions from healing casts."""

import math

from wowcli.gameplay import auras


ACTIVATION = 109964
SHIELD = 114908
HEALS = {2050, 2060, 2061, 596}


def active(play, caster):
    aura = auras.observed_aura(play.combat.auras.get(caster, {}), ACTIVATION, caster)
    return aura is not None and auras.reported_aura(aura)["remaining_ms"] != 0


def current_shield(play, caster, target):
    aura = auras.observed_aura(play.combat.auras.get(target, {}), SHIELD, caster)
    return aura if aura is not None and auras.reported_aura(aura)["remaining_ms"] != 0 else None


def _capacity(aura):
    amounts = aura["effect_amounts"]
    if aura["effect_mask"] & 1 and amounts and math.isfinite(amounts[0]) and amounts[0] >= 0:
        return int(amounts[0])
    return None


def confirmed_shield(play, caster, target, before):
    current = current_shield(play, caster, target)
    if current is None or (before is not None and current[:2] == before[:2]):
        return None
    aura = auras.reported_aura(current)
    capacity = _capacity(aura)
    previous = _capacity(before[2]) if before is not None else None
    delta = capacity - previous if capacity is not None and previous is not None else None
    change = auras.observed_change(before, current)
    if delta is not None and delta > 0:
        change = "increased"
    if change is None:
        return None
    return {"target_guid": str(target), "status": change, "aura": aura, "remaining_absorb": capacity,
            "previous_absorb": previous, "capacity_delta": delta}
