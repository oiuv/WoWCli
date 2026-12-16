"""Read-only views of a build 18414 wild pet encounter."""

from wowcli.gameplay.pets import battle_effects, battle_moves, capture, damage, families

TRAP_STATUS = {
    0: "disabled", 1: "ready", 3: "dead_pet", capture.HEALTH_TOO_HIGH: "health_too_high",
    5: "collection_limit", 6: "not_capturable", 7: "npc_pet", 8: "already_trapped",
}


def _identity(pet):
    return {"side": "wild" if pet["team"] else "player", "slot": pet["index"] + 1,
            "pet_id": str(pet["pet_id"]) if pet["pet_id"] else None,
            "species": pet["species"], "quality": pet["quality"],
            "quality_name": capture.quality_name(pet["quality"])}


def _forfeit(game):
    """Use remaining health, including the back line, as in PetBattle::EndBattle."""
    percent = game.forfeit_penalty
    if percent is None or not 0 <= percent <= 100:
        return None
    pets = []
    for index, pet in sorted(game.pets.items()):
        if pet["team"]:
            continue
        hp = pet["health"]
        loss = hp * percent // 100
        pets.append({"slot": index + 1, "pet_id": str(pet["pet_id"]) if pet["pet_id"] else None,
                     "health": hp, "estimated_loss": loss, "estimated_health": hp - loss})
    return {"penalty_pct": percent, "pets": pets}


def _initiative(game):
    """Compare the front pets' last reported speeds as PetBattle::GetFirstAttackingTeam does."""
    player, wild = (game.pets[slot] for slot in game.fronts)
    own, enemy = player.get("speed"), wild.get("speed")
    result = {"player_speed": own, "wild_speed": enemy, "first": None}
    if game.flags & battle_moves.REPLACE_FRONT or not player["health"] or not wild["health"]:
        return dict(result, status="replacement")
    if own is None or enemy is None:
        return dict(result, status="unknown")
    if own == enemy:
        return dict(result, status="tie")
    return dict(result, status="speed", first="player" if own > enemy else "wild")


def snapshot(world):
    game = world.wild_battle
    if not game.active:
        return game.result or {"status": "idle"}
    if game.error:
        return {"status": "invalid", "error": game.error}
    names = battle_moves.ability_names(world)
    pets = []
    for index, pet in sorted(game.pets.items()):
        abilities = [{"id": skill["id"], "name": names.get(skill["id"]), "slot": skill["slot"] + 1,
                      "cooldown": skill["cooldown"], "lockdown": skill["lockdown"]}
                     for skill in pet["abilities"]]
        pets.append(dict(_identity(pet), front=index in game.fronts, level=pet["level"], xp=pet["xp"],
                         health=pet["health"], max_health=pet["max_health"], power=pet.get("power"),
                         speed=pet.get("speed"), abilities=abilities, **battle_effects.snapshot(pet, names)))
    families.enrich(world.client_catalog, pets)
    fronts = {pet["side"]: pet for pet in pets if pet["front"]}
    trap = capture.trap_health(game)
    for side, opposing_side in (("player", "wild"), ("wild", "player")):
        caster, target = fronts[side], fronts[opposing_side]
        for move in caster["abilities"]:
            move["damage_estimate"] = damage.estimate(world.client_catalog, caster, target, move,
                                                      trap if side == "player" else None)
    return {"status": "active", "wild_guid": str(game.wild_guid) if game.wild_guid else None,
            "location": game.location, "round": game.round, "input_flags": game.flags,
            "initiative": _initiative(game), "forfeit": _forfeit(game),
            "trap_ability": ({"ability_id": game.trap_ability, "name": names.get(game.trap_ability)}
                             if game.trap_ability else None),
            "must_replace": bool(game.flags & battle_moves.REPLACE_FRONT),
            "swap_locked": bool(game.flags & battle_moves.LOCK_SWAP),
            "abilities_locked": bool(game.flags & battle_moves.LOCK_ABILITIES),
            "trap_chance": capture.trap_chance(game, world.client_catalog),
            "trap_code": game.trap, "trap_status": TRAP_STATUS.get(game.trap, "unknown"),
            "trap_ready": game.trap == battle_moves.TRAP_READY, "trap_health": trap,
            "pets": pets, "commands": battle_moves.commands(game, world)}


def final_header(reader):
    reader.read_bit()
    player_won, wild_won = reader.read_bit(), reader.read_bit()
    count = reader.read_bits(20)
    if count > 6:
        raise ValueError("too many pets in final battle data")
    pet_bits = [reader.read_bits(7) for _ in range(count)]
    winner = "player" if player_won else "wild" if wild_won else "none"
    return winner, pet_bits


def settlement(game, reader):
    winner, flags = final_header(reader)
    # This realm always sets the trailing UI bit, including on wins.
    reader.read_bit()
    pets = {}
    for bits in flags:
        health = reader.read_u32()
        old_level = None if bits & 0x02 else reader.read_u16()
        xp = None if bits & 0x08 else reader.read_u16()
        index = reader.read_u8()
        level = None if bits & 0x40 else reader.read_u16()
        maximum = reader.read_u32()
        if index in pets or index not in game.pets:
            raise ValueError("invalid slot in final battle data")
        pet = game.pets[index]
        pets[index] = dict(_identity(pet), participated=bool(bits & 0x10), captured=bool(bits & 0x04),
                           level_before=pet["level"], reported_old_level=old_level, level=level,
                           xp_before=pet["xp"], xp=xp, health=health, max_health=maximum)
    reader.read_u32()  # Player team NPC template
    reader.read_u32()  # Opponent team NPC template
    if reader.pos != len(reader.data) or pets.keys() != game.pets.keys():
        raise ValueError("inconsistent final battle data")
    rows = [pets[index] for index in sorted(pets)]
    return {"status": "finished", "wild_guid": str(game.wild_guid) if game.wild_guid else None,
            "winner": winner, "captured": sum(row["captured"] for row in rows), "pets": rows}
