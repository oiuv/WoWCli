"""Build 18414 pet families and direct damage type modifiers."""

# Indices match BattlePetFamily in BattlePet.h.
FAMILIES = ("humanoid", "dragonkin", "flying", "undead", "critter", "magic",
            "elemental", "beast", "aquatic", "mechanical")

# Effects that call CalculateDamage in this realm's BattlePetAbilityEffect.cpp.
DAMAGE_EFFECTS = {24, 27, 76, 96, 103, 149}


def name(family):
    return FAMILIES[family] if family is not None and 0 <= family < len(FAMILIES) else None


def skill_types(catalog):
    try:
        return catalog.battle_pet_skill_types
    except (OSError, ValueError):
        return {}


def skill(abilities, ability):
    family, cooldown = abilities.get(ability, (None, None))
    return {"family": family, "family_name": name(family), "base_cooldown": cooldown}


def enrich(catalog, rows):
    abilities = skill_types(catalog)
    try:
        species = catalog.battle_pet_species_families
    except (OSError, ValueError):
        species = {}
    try:
        effects = catalog.battle_pet_effect_properties
        modifiers = catalog.battle_pet_damage_modifiers
    except (OSError, ValueError):
        effects, modifiers = {}, {}

    fronts = {pet["side"]: pet for pet in rows if pet["front"]}
    for pet in rows:
        family = species.get(pet["species"])
        pet.update(family=family, family_name=name(family))
        opponent = fronts["wild" if pet["side"] == "player" else "player"]
        defending = species.get(opponent["species"])
        for move in pet["abilities"]:
            move.update(skill(abilities, move["id"]), damage_vs_front=None)
            if not DAMAGE_EFFECTS.intersection(effects.get(move["id"], ())):
                continue
            value = modifiers.get((defending, move["family"]))
            if value is not None:
                relation = "strong" if value > 1 else "weak" if value < 1 else "neutral"
                move["damage_vs_front"] = {"slot": opponent["slot"], "matchup": relation, "multiplier": value}
