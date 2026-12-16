"""Cast Haunt and report the observed shard, impact, and debuff receipts."""

import math
import time

from wowcli.gameplay import auras, reactions, spell_info, targeting
from wowcli.session import emit_data


SPELL = 48181
SHARD_POWER, SHARD_SLOT, SHARD_COST = 7, 1, 100
DEFAULT_TIMEOUT = 6.0
USAGE = "usage: haunt TARGET [preview=1] [timeout=SECONDS]"


def _effect(play, guid, caster):
    observed = auras.observed_aura(play.combat.auras.get(guid, {}), SPELL, caster)
    if observed is not None and auras.reported_aura(observed)["remaining_ms"] != 0:
        return observed
    return None


def _impact(world, target_guid, checkpoint):
    caster = str(world.char_guid)
    return next((row for row in world.combat_log.events
                 if row["sequence"] > checkpoint and row["type"] == "damage" and row["method"] == "spell"
                 and row["spell_id"] == SPELL and row["source_guid"] == caster
                 and row["target_guid"] == str(target_guid)), None)


def _run(world, token, preview, timeout, power_field, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "request_sent": False, "preview": preview}
    if (me is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    guid = targeting.resolve(world, token)
    target = play.objs.get(guid)
    if target is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=target.entry)
    if target.kind != "unit" or not target.attackable():
        return dict(result, status="invalid_target")
    if not target.alive():
        return dict(result, status="target_dead")
    if reactions.Reactions(world, reaction_fields).describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    position = target.position()
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    reach = me.combat_reach + target.combat_reach
    bounds = spell_info.range_bounds(distance, reach, 0, {"min": 0.0, "max": 40.0}, target.entry)
    shard_field = power_field + SHARD_SLOT
    balance = me.fields.get(shard_field)
    before = _effect(play, guid, caster)
    result.update(range=bounds, distance_yards=round(distance, 2),
                  expected_shard_cost=SHARD_COST, shard_units_before=balance,
                  aura_before=auras.reported_aura(before) if before is not None else None)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if balance is not None and balance < SHARD_COST:
        return dict(result, status="insufficient_shards")
    if preview:
        cooldown = play.combat.blocking_cooldown(
            caster, spell_id=SPELL, catalog=world.client_catalog, include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    checkpoint = world.combat_log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    power = cast.get("power_after")
    result["shard_units_after_cast"] = power["current"] if power and power["type"] == SHARD_POWER else None
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit", shard_units_observed=me.fields.get(shard_field))

    current = damage = change = None

    def observed():
        nonlocal current, damage, change
        if not same_context():
            return True
        damage = _impact(world, guid, checkpoint)
        current = _effect(play, guid, caster)
        change = auras.observed_change(before, current)
        # The projectile's damage and aura can arrive after the cast receipt.
        return damage is not None and (change is not None or not target.alive())

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    observed()
    result.update(direct_damage=damage, shard_units_observed=me.fields.get(shard_field),
                  aura_after=auras.reported_aura(current) if current is not None else None)
    if change:
        return dict(result, status=change)
    if damage is not None and (damage["overkill"] > 0 or not target.alive()):
        return dict(result, status="target_died")
    return dict(result, status="aura_unconfirmed")


def execute(world, args, positional, options, power_field, reaction_fields):
    if (len(positional) != 1 or len(args) != 1 + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("haunt timeout must be finite and positive")
    result = _run(world, positional[0], "preview" in options, timeout, power_field, reaction_fields)
    emit_data(world, "haunt", result)
