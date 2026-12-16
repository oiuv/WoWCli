"""Per-pet effects observed during a wild encounter on build 18414."""

# Percentage states from BattlePet.h. Other state changes stay in the round log.
MODIFIERS = {23: "damage_dealt_pct", 24: "damage_taken_pct", 25: "speed_pct",
             65: "healing_dealt_pct", 66: "healing_taken_pct"}
HIT_STATES = {29: "untargetable", 41: "accuracy_pct", 73: "dodge_pct"}


def apply(pets, row):
    """Apply the ordered event to the affected pets, independent of log retention."""
    kind = row["type"]
    for target in row["targets"]:
        if target["slot"] is None:
            continue
        pet = pets.get(target["slot"] - 1)
        if pet is None:
            continue
        if kind == "trap" and target.get("caught") is False and pet["team"] == 1:
            pet["failed_traps"] = pet.get("failed_traps", 0) + 1
        elif kind in ("max_health", "speed", "power") and "value" in target:
            pet[kind] = target["value"]
        elif kind == "state" and target.get("state_id") in MODIFIERS:
            name = MODIFIERS[target["state_id"]]
            modifiers = pet.setdefault("modifiers", {})
            if target["value"]:
                modifiers[name] = target["value"]
            else:
                modifiers.pop(name, None)
        elif kind == "state" and target.get("state_id") in HIT_STATES:
            name = HIT_STATES[target["state_id"]]
            pet.setdefault("hit_states", {})[name] = target["value"]
        elif target.get("aura_id"):
            # PetBattle::AddAura reports even a rejected application. Only flags=0
            # creates an instance. IDs are local to the target, even across swaps.
            auras = pet.setdefault("auras", {})
            key = target["aura_id"]
            if kind == "aura_remove":
                auras.pop(key, None)
            elif kind == "aura_change" or (kind == "aura_apply" and not row["flags"]):
                auras[key] = {"aura_id": key, "ability_id": target["aura_ability_id"],
                              "source_slot": row["source_slot"], "current_turn": target["current_turn"],
                              "turns_remaining": target["turns_remaining"]}


def snapshot(pet, names):
    hit = pet.get("hit_states", {})
    return {"auras": [dict(row, name=names.get(row["ability_id"]))
                      for row in pet.get("auras", {}).values()],
            "modifiers": dict(pet.get("modifiers", {})),
            "hit_states": {"accuracy_pct": hit.get("accuracy_pct", 0), "dodge_pct": hit.get("dodge_pct", 0),
                           "targetable": not hit.get("untargetable", 0)}}
