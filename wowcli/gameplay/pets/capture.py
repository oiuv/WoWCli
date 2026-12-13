"""Quality labels and the health requirement for trapping wild pets."""

from wowcli.gameplay.pets import battle_moves


# BattlePetMgr accepts qualities up to ITEM_QUALITY_LEGENDARY.
QUALITY = ("poor", "common", "uncommon", "rare", "epic", "legendary")
HEALTH_TOO_HIGH = 4


def quality_name(value):
    return QUALITY[value] if 0 <= value < len(QUALITY) else None


def trap_chance(game, catalog):
    """Estimate the next legal throw using this battle's failed attempts on the same pet."""
    if game.trap != battle_moves.TRAP_READY or not game.trap_ability:
        return None
    index = game.fronts[1]
    target = game.pets[index]
    try:
        parameters = catalog.battle_pet_trap_parameters.get(game.trap_ability)
    except (OSError, ValueError):
        return None
    if not parameters or not target["health"]:
        return None
    base, increase = parameters
    misses = target.get("failed_traps", 0)
    return {"slot": index + 1, "failed_attempts": misses, "base_pct": base,
            "increase_per_failure_pct": increase, "estimated_pct": min(100, base + misses * increase)}


def trap_health(game):
    """Report thresholds without inferring trap availability from health."""
    if game.trap not in (battle_moves.TRAP_READY, HEALTH_TOO_HIGH):
        return None
    index = game.fronts[1]
    wild = game.pets[index]
    hp = wild["health"]
    # PetBattleTeam::GetTrapStatus compares against CalculatePct(maxHealth, 35).
    threshold = wild["max_health"] * 35 // 100
    if hp <= 0 or threshold < 1:
        return None
    return {"slot": index + 1, "threshold": threshold, "damage_needed": max(0, hp - threshold),
            "max_nonlethal_damage": hp - 1}
