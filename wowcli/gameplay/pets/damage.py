"""Aiming information for simple single-hit wild pet abilities."""

import struct


BEAST, MAGIC = 7, 5


def _add_percent(points, percent):
    amount = points * percent
    # CalculatePct truncates negative modifiers toward zero.
    return points + (amount // 100 if amount >= 0 else -(-amount // 100))


def _power_bounds(shown_power, damage_dealt_pct):
    """Invert BattlePet::GetPower, which applies the modifier and truncates to whole power."""
    scale = 100 + damage_dealt_pct
    lower, upper = shown_power * 100, (shown_power + 1) * 100 - 1
    if damage_dealt_pct >= 0:
        return (lower * 100 + scale - 1) // scale, ((upper + 1) * 100 - 1) // scale
    # Truncating a negative modifier rounds the modified power up before division.
    return max(0, (lower - 1) * 100 // scale + 1), upper * 100 // scale


def _loss(points, raw_power, critical, dealt, taken, family_pct, target, nonlethal):
    power_pct = raw_power // 20 + (100 if critical else 0)
    damage = _add_percent(points, power_pct)
    for modifier in (dealt, taken, family_pct):
        damage = _add_percent(damage, modifier)
    if target["family"] == MAGIC:
        damage = min(damage, target["max_health"] * 35 // 100)
    return min(damage, target["health"] - int(nonlethal))


def estimate(catalog, caster, target, move, trap):
    """Estimate immediate health loss if this hit lands against the current front pet."""
    matchup = move.get("damage_vs_front")
    power = caster.get("power")
    if not matchup or caster.get("family") is None or power is None or not caster["health"] or not target["health"]:
        return None
    try:
        effect = catalog.battle_pet_single_hits.get(move["id"])
    except (OSError, ValueError, struct.error):
        return None
    if effect is None:
        return None
    dealt = caster["modifiers"].get("damage_dealt_pct", 0)
    taken = target["modifiers"].get("damage_taken_pct", 0)
    if dealt <= -100 or taken < -100:
        return None
    family_pct = round(matchup["multiplier"] * 100) - 100
    if caster["family"] == BEAST and caster["health"] * 100 // caster["max_health"] < 50:
        family_pct += 25
    raw_min, raw_max = _power_bounds(power, dealt)
    if raw_min > raw_max:
        return None
    attacker_states, target_states = caster["hit_states"], target["hit_states"]
    base_accuracy = effect["accuracy_pct"]
    penalty = max(0, target["level"] - caster["level"]) * 2
    hit = base_accuracy + attacker_states["accuracy_pct"] - target_states["dodge_pct"] - penalty
    result = {"target_slot": target["slot"], "base_accuracy_pct": base_accuracy, "level_penalty_pct": penalty,
              "hit_chance_pct": min(100, max(0, hit)) if target_states["targetable"] else 0,
              "nonlethal_effect": effect["nonlethal"]}
    for key, critical in (("normal_hit", False), ("critical_hit", True)):
        low, high = (_loss(effect["points"], raw, critical, dealt, taken, family_pct, target, effect["nonlethal"])
                     for raw in (raw_min, raw_max))
        hp = target["health"]
        after = {"min": hp - high, "max": hp - low}
        result[key] = {"damage": {"min": low, "max": high}, "remaining_health": after,
                       "can_defeat": after["min"] == 0,
                       "all_outcomes_in_trap_health": (None if trap is None else
                                                       0 < after["min"] <= after["max"] <= trap["threshold"])}
    return result
