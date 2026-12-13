"""Player readiness and build 18414 wild battle request failures."""

import math

from wowcli.packet import ByteReader
from wowcli.session import emit_data


# PetBattleRequest results from PetBattle.h. A local check has no wire code.
IN_COMBAT = 5
DEAD = 6
FAILURES = {
    0: ("failed", "Check your character and target."),
    1: ("not_here", "Move to a location that permits pet battles."),
    2: ("flying", "Land before starting a pet battle."),
    3: ("uneven_ground", "Move to open, level ground near the target."),
    4: ("area_not_clear", "Move away from obstacles."),
    IN_COMBAT: ("already_in_combat", "Finish character combat first. Check attack-state and state."),
    DEAD: ("dead", "The player must be alive. Check state."),
    7: ("seated", "Stand up before starting a battle."),
    8: ("cannot_interact", "Check that the pet is still accessible with pet-battle-find."),
    9: ("too_far", "Move closer and check the individual with pet-battle-find."),
    10: ("invalid_target", "Choose a visible wild pet from pet-battle-find."),
    11: ("training_required", "Check pet-training before visiting a trainer."),
    12: ("declined", "The battle was declined."),
    13: ("already_in_pet_battle", "Check pet-battle-state before starting another battle."),
    14: ("empty_lineup", "Check pet-lineup and use pet-equip to assign a pet."),
    15: ("all_pets_dead", "Check pet-lineup and heal your pets with pet-heal."),
    16: ("empty_first_slot", "Check pet-training and pet-lineup. Assign a pet with pet-equip 1 PET_ID."),
    17: ("journal_locked", "Wait for the journal to be released."),
    18: ("target_in_battle", "Choose another available individual with pet-battle-find."),
}


def location(body, map_id):
    """Decode the layout returned before the lineup. It is optional for playing the match."""
    if body is None:
        return None
    reader = ByteReader(body)
    if len(body) not in (37, 41, 45):
        return {"status": "invalid"}
    x, y, py, px, pz, wy, wx, wz, z = (reader.read_f32() for _ in range(9))
    has_facing, has_result = not reader.read_bit(), not reader.read_bit()
    if reader.remaining() != 4 * (has_facing + has_result):
        return {"status": "invalid"}
    result = reader.read_u32() if has_result else None
    facing = reader.read_f32() if has_facing else None
    if not all(math.isfinite(v) for v in (x, y, z, px, py, pz, wx, wy, wz, facing or 0)):
        return {"status": "invalid"}
    return {"status": "reported", "map": map_id, "origin": [x, y, z],
            "player": [px, py, pz], "wild": [wx, wy, wz],
            "facing": facing, "location_result": result}


def reject(world, target, code, *, local=False):
    reason, hint = FAILURES.get(code, ("unknown", "Check the realm's pet battle response."))
    emit_data(world, "pet_battle_blocked", {
        "source": "client" if local else "server", "code": None if local else code,
        "requested_guid": str(target) if target is not None else None,
        "reason": reason, "hint": hint,
    })
    message = "cannot start wild pet battle" if local else f"wild pet battle refused by server (code {code})"
    raise ValueError(f"{message} [{reason}]. {hint}")


def check_player(world, target):
    if world.play.is_dead():
        reject(world, target, DEAD, local=True)
    if world.play.in_combat():
        reject(world, target, IN_COMBAT, local=True)
