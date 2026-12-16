"""Apply Immolate and confirm the caster's damage-over-time effects."""

import math
import time

from wowcli.gameplay import auras, brimstone, reactions, spell_info, targeting
from wowcli.session import emit_data


SPELL = 348
AREA_SPELL = brimstone.VARIANTS[SPELL]
SPELLS = (SPELL, AREA_SPELL)
CAST_RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 8.0
USAGE = ("usage: immolate status TARGET | immolate TARGET "
         "[preview=1] [wait=SECONDS] [timeout=SECONDS]")


def _effect(play, guid, caster, spell):
    observed = auras.observed_aura(play.combat.auras.get(guid, {}), spell, caster)
    if observed is not None and auras.reported_aura(observed)["remaining_ms"] != 0:
        return observed
    return None


def _target_view(play, guid, caster):
    effects = (_effect(play, guid, caster, spell) for spell in SPELLS)
    return {"auras": [auras.reported_aura(effect) for effect in effects if effect is not None],
            "aura_baseline_received": guid in play.combat.complete_auras}


def _observe_impact(world, spell, hits, prior, checkpoint, started, deadline, same_session):
    play, caster = world.play, world.char_guid
    damage, effects = {}, {}

    def observe():
        if not same_session():
            return True
        damage.update(world.combat_log.direct_spell_damage(caster, spell, hits, checkpoint))
        for guid in hits - effects.keys():
            current = _effect(play, int(guid), caster, spell)
            if current is None or current[1] < started:
                continue
            change = auras.observed_change(prior.get(guid), current)
            if change is not None:
                effects[guid] = {"target_guid": guid, "change": change, "aura": auras.reported_aura(current)}
        lethal = {guid for guid, row in damage.items() if row["overkill"] > 0
                  or ((unit := play.objs.get(int(guid))) is not None and not unit.alive())}
        return hits <= damage.keys() and hits <= effects.keys() | lethal

    play._wait(observe, max(0.0, deadline - time.monotonic()), step=0.05)
    return damage, effects


def _watch_ticks(world, spell, targets, previous, wait, same_session):
    log, caster = world.combat_log, world.char_guid
    ticks = []

    def observe():
        nonlocal previous
        if not same_session():
            return True
        ticks.extend(log.spell_damage_since(caster, spell, previous, targets=targets, method="periodic"))
        previous = log.sequence
        return False

    world.play._wait(observe, wait, step=0.1)
    return ticks


def _run(world, token, read_only, preview, timeout, wait, unit_start, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"preview": preview, "request_sent": False}
    if (player is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")

    guid = targeting.resolve(world, token)
    target = play.objs.get(guid)
    if target is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=target.entry, **_target_view(play, guid, caster))
    if read_only:
        return dict(result, status="observed")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    override = brimstone.spell_variant(world, SPELL)
    spell = override["spell_id"] if override else SPELL
    if spell not in SPELLS:
        return dict(result, status="unexpected_variant", spell_id=spell, override=override)
    result.update(spell_id=spell, mode="area" if spell == AREA_SPELL else "target")

    if target.kind != "unit" or not target.alive() or not target.attackable():
        return dict(result, status="invalid_target")
    relations = reactions.Reactions(world, reaction_fields)
    if relations.describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    position = target.position()
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    reach = player.combat_reach + target.combat_reach
    bounds = spell_info.range_bounds(distance, reach, 0, CAST_RANGE, target.entry)
    result.update(range=bounds, distance_yards=round(distance, 2))
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    cost = play.combat.spell_costs.estimate_action(world, SPELL, unit_start, override)
    result["cost"] = cost
    if cost.get("status") == "estimated" and cost.get("sufficient") is False:
        return dict(result, status="insufficient_power")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        if spell == AREA_SPELL:
            result["candidates"] = brimstone.preview_candidates(world, position, relations)
        return dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    prior = {str(member): effect for member in play.combat.auras
             if (effect := _effect(play, member, caster, spell)) is not None}
    checkpoint = world.combat_log.sequence
    started = time.monotonic()
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True, fallback_override=override)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != spell:
        return dict(result, status="unexpected_variant")

    hits = set(cast["hits"]) - {str(caster)}
    if not hits:
        return dict(result, status="target_not_hit")
    damage, effects = _observe_impact(world, spell, hits, prior, checkpoint, started, started + timeout, same_session)
    if not same_session():
        return dict(result, status="session_changed")
    wait = wait if effects else 0
    ticks = _watch_ticks(world, spell, effects, cast["combat_log_sequence"], wait, same_session) if wait else []
    if not same_session():
        return dict(result, status="session_changed")
    result.update(direct_damage=list(damage.values()), effects=list(effects.values()),
                  unconfirmed_hit_guids=sorted(hits - effects.keys()),
                  periodic_damage=ticks, observation_seconds=wait)
    return dict(result, status="aura_observed" if effects else "aura_unconfirmed")


def execute(world, args, positional, options, unit_start, reaction_fields):
    if len(args) == 2 and args[0] == "status" and len(positional) == 2:
        result = _run(world, positional[1], True, False, DEFAULT_TIMEOUT, 0, unit_start, reaction_fields)
    else:
        if (len(positional) != 1 or len(args) != len(positional) + len(options)
                or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"):
            raise ValueError(USAGE)
        timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
        wait = float(options.get("wait", 0))
        if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
            raise ValueError("immolate timeout must be positive and wait must be nonnegative and finite")
        result = _run(world, positional[0], False, "preview" in options, timeout, wait, unit_start, reaction_fields)
    emit_data(world, "immolate", result)
