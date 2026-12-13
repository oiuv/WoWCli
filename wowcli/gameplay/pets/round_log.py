"""Short history of the server's wild battle rounds, in packet order."""

from collections import deque

from wowcli.gameplay.pets import battle_moves
from wowcli.session import emit_data


EFFECT_TYPES = ("health", "aura_apply", "aura_remove", "aura_change", "active_pet", "trap",
                "state", "max_health", "speed", "power", "trigger", "ability_change", "emote")
FLAGS = {1: "skip_turn", 2: "miss", 4: "critical", 8: "blocked", 16: "dodge", 32: "heal",
         128: "reflect", 256: "absorb", 512: "immune", 1024: "strong", 2048: "weak", 4096: "hit"}
# CalculateDamage adds hit and critical bits after the accuracy roll.
FAILED = (2, 8, 16, 128, 512)
LIMIT = 20


def _signed(n):
    return n if n < 2**31 else n - 2**32


def _health_outcome(change, flags):
    if change is None:
        return "unknown"
    if change:
        return "damage" if change < 0 else "healing"
    return next((FLAGS[mask] for mask in FAILED if flags & mask), "unchanged")


def _target(kind, index, values, effect, hp, flags):
    row = {"slot": index + 1 if index is not None else None}
    if kind == 3:
        value = values[0]
        if index in hp:
            row.update(health_before=hp[index], health_change=value - hp[index])
            hp[index] = value
        row["health"] = value
        row["outcome"] = _health_outcome(row.get("health_change"), flags)
    elif kind == 0:
        if effect == 5:
            # HandleCatch also sets the miss bit on a successful throw in this build.
            row["caught"] = bool(values[0])
        else:
            row["value"] = values[0]
    elif kind == 1:
        row.update(state_id=values[0], value=_signed(values[1]))
    elif kind == 7:
        row.update(aura_id=values[0], turns_remaining=_signed(values[1]),
                   current_turn=values[2], aura_ability_id=values[3])
    return row


class BattleLog:
    def __init__(self):
        self.rounds = deque(maxlen=LIMIT)

    def record(self, world, game, number, effects):
        try:
            abilities = world.client_catalog.battle_pet_effect_abilities
        except (OSError, ValueError):
            abilities = {}
        names = battle_moves.ability_names(world)
        hp = {index: pet["health"] for index, pet in game.pets.items()}
        rows = []
        for effect, source, effect_id, flags, targets in effects:
            if effect in (13, 14):  # Aura processing delimiters
                continue
            kind = EFFECT_TYPES[effect] if effect < len(EFFECT_TYPES) else "unknown"
            ability = abilities.get(effect_id)
            changes = [_target(*target, effect, hp, flags) for target in targets]
            display_flags = flags
            if effect == 5:
                display_flags &= ~2  # The trap result is in the target value.
            elif any(flags & bit for bit in FAILED):
                display_flags &= ~(4096 | 4)
            labels = [label for bit, label in FLAGS.items() if display_flags & bit]
            row = {"type": kind, "source_slot": source + 1 if source is not None else None,
                   "effect_id": effect_id, "ability_id": ability, "ability": names.get(ability),
                   "flags": flags, "tags": labels, "targets": changes}
            if effect in (7, 8, 9):
                for change in changes:
                    index = change["slot"] - 1 if change["slot"] else None
                    if index in game.pets and "value" in change:
                        game.pets[index][kind] = change["value"]
            rows.append(row)
        turn = {"round": number, "effects": rows}
        self.rounds.append(turn)
        emit_data(world, "pet_battle_round", turn)

    def recent(self, game, args):
        if len(args) > 1:
            raise ValueError("usage: pet-battle-log [N]")
        count = int(args[0]) if args else 3
        if not 1 <= count <= LIMIT:
            raise ValueError(f"request 1 to {LIMIT} rounds")
        return {"wild_guid": str(game.wild_guid) if game.wild_guid else None,
                "retained": len(self.rounds), "rounds": list(self.rounds)[-count:]}
