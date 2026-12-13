"""Quality labels and the health requirement for trapping wild pets."""

from wowcli.gameplay.pets import battle_moves


# BattlePetMgr accepts qualities up to ITEM_QUALITY_LEGENDARY.
QUALITY = ("poor", "common", "uncommon", "rare", "epic", "legendary")
HEALTH_TOO_HIGH = 4


def quality_name(value):
    return QUALITY[value] if 0 <= value < len(QUALITY) else None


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
