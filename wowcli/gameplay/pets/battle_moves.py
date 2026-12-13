"""Offer and validate wild battle moves using the same observed input flags."""

TRAP_READY = 1
LOCK_ABILITIES = 0x03
LOCK_SWAP = 0x04
REPLACE_FRONT = 0x08


def ability_names(world):
    try:
        return world.client_catalog.battle_pet_ability_names
    except (OSError, ValueError):
        return {}


def _ability_id(world, skills, query):
    if query.isdecimal():
        return int(query)
    names = ability_names(world)
    matches = [row["id"] for row in skills if (names.get(row["id"]) or "").casefold() == query.casefold()]
    if len(matches) != 1:
        raise ValueError("use an exact ability name on the active pet or an ID from pet-battle-state")
    return matches[0]


def select(game, world, verb, args):
    """Return the ability and zero-based team index sent for an allowed input."""
    if verb == "pet-battle-cast":
        if not args:
            raise ValueError("usage: pet-battle-cast ABILITY_ID_OR_NAME")
    elif len(args) != int(verb == "pet-battle-swap"):
        raise ValueError("invalid arguments for " + verb)
    if game.flags & LOCK_ABILITIES and not game.flags & REPLACE_FRONT:
        raise ValueError("a multi-turn ability is in progress, check pet-battle-state again")
    if verb == "pet-battle-forfeit":
        return None, None
    current = game.fronts[0]
    pet = game.pets[current]
    if verb == "pet-battle-swap":
        if game.flags & LOCK_SWAP and not game.flags & REPLACE_FRONT:
            raise ValueError("the server has locked pet swaps")
        front = int(args[0]) - 1
        other = game.pets.get(front)
        if not other or other["team"] or not other["health"] or front == current:
            raise ValueError("choose a living player pet on the bench")
        return None, front
    if game.flags & REPLACE_FRONT or not pet["health"]:
        raise ValueError("the server requires a replacement pet")
    if verb == "pet-battle-catch":
        if game.trap != TRAP_READY:
            raise ValueError("the server has not enabled the trap")
        return None, None
    if verb == "pet-battle-pass":
        # Build 18414 models a pass as choosing the same living pet again.
        return None, current
    if verb != "pet-battle-cast":
        raise ValueError("unknown pet battle action")
    skills = pet["abilities"]
    ability = _ability_id(world, skills, " ".join(args))
    skill = next((row for row in skills if row["id"] == ability), None)
    if skill is None:
        raise ValueError("ability is not on the active pet")
    if skill["cooldown"] or skill["lockdown"]:
        raise ValueError(f"ability {ability} is unavailable (cooldown={skill['cooldown']}, lockdown={skill['lockdown']})")
    return ability, None


def commands(game, world):
    """Return executable choices without choosing a combat strategy."""
    front = game.pets[game.fronts[0]]
    choices = [("pet-battle-cast", [str(row["id"])]) for row in front["abilities"]]
    choices.extend(("pet-battle-swap", [str(index + 1)]) for index in sorted(game.pets)
                   if not game.pets[index]["team"] and index != game.fronts[0])
    choices.extend((verb, []) for verb in ("pet-battle-catch", "pet-battle-pass", "pet-battle-forfeit"))
    result = []
    for verb, args in choices:
        try:
            select(game, world, verb, args)
        except ValueError:
            continue
        result.append(" ".join([verb, *args]))
    return result
