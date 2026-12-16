"""Apply Demonology's Doom and observe periodic damage and Wild Imps."""

import math
import time

from wowcli.gameplay import auras, combat_log, metamorphosis, reactions, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


CORRUPTION, SPELL = 172, 603
WILD_IMP, FEL_FIREBOLT, WILD_IMP_ENTRY = 104317, 104318, 55659
FURY_COST = 60
RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 5.0
DEFAULT_WATCH = 17.0
USAGE = "usage: doom TARGET [preview=1] [timeout=SECONDS] [wait=SECONDS] | doom watch TARGET [wait=SECONDS]"


def _effect(world, guid):
    observed = auras.observed_aura(world.play.combat.auras.get(guid, {}), SPELL, world.char_guid)
    return observed if observed is not None and auras.reported_aura(observed)["remaining_ms"] != 0 else None


def _owned_imps(world, owner_fields):
    for unit in world.play.objs.values():
        if (unit.kind == "unit" and unit.entry == WILD_IMP_ENTRY
                and combat_log.summon_owner(world.combat_log, unit, owner_fields, (WILD_IMP,)) == world.char_guid):
            yield unit


def _observe(world, target, wait, same_context, owner_fields):
    play, log = world.play, world.combat_log
    caster, guid = str(world.char_guid), str(target.guid)
    checkpoint = log.sequence
    ticks, summons, bolts = [], [], []
    previously_visible = {unit.guid for unit in _owned_imps(world, owner_fields)}
    newly_visible = {}
    summoned_guids = set()
    stopped_at = None
    end = "window_elapsed"

    def collect():
        nonlocal checkpoint, stopped_at, end
        if not same_context():
            end = "session_changed"
            return True
        for unit in _owned_imps(world, owner_fields):
            if unit.guid not in previously_visible:
                newly_visible.setdefault(str(unit.guid), {"guid": str(unit.guid), "entry": unit.entry})
        for row in log.events:
            if row["sequence"] <= checkpoint:
                continue
            if row["type"] == "summon" and row["source_guid"] == caster and row["spell_id"] == WILD_IMP:
                summons.append(row)
                summoned_guids.add(row["target_guid"])
            if row["type"] != "damage":
                continue
            if (row["spell_id"] == SPELL and row["method"] == "periodic"
                    and row["source_guid"] == caster and row["target_guid"] == guid):
                ticks.append(row)
            if row["spell_id"] == FEL_FIREBOLT:
                bolts.append(row)
        checkpoint = log.sequence
        if play.objs.get(target.guid) is not target:
            end = "target_not_visible"
        elif not target.alive():
            end = "target_died"
        elif _effect(world, target.guid) is None:
            end = "aura_ended"
        else:
            end, stopped_at = "window_elapsed", None
            return False
        now = time.monotonic()
        stopped_at = now if stopped_at is None else stopped_at
        return now - stopped_at >= 0.25

    play._wait(collect, wait, step=0.05)
    imp_guids = summoned_guids | newly_visible.keys()
    return {"end_reason": end, "ticks": ticks, "critical_ticks": sum(row["critical"] for row in ticks),
            "effective_damage": sum(row["effective_amount"] for row in ticks),
            "wild_imp_summons": summons, "newly_visible_wild_imps": list(newly_visible.values()),
            "wild_imp_firebolts": [row for row in bolts if row["source_guid"] in imp_guids]}


def _run(world, token, preview, timeout, wait, watch, unit_start, reaction_fields, owner_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"spell_id": SPELL, "action": "watch" if watch else "cast", "preview": preview, "request_sent": False}
    if player is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    guid = targeting.resolve(world, token)
    target = play.objs.get(guid)
    if target is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=target.entry)
    previous = _effect(world, guid)
    result["aura_before"] = auras.reported_aura(previous) if previous is not None else None

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    if watch:
        if previous is None:
            return dict(result, status="doom_not_observed")
        return dict(result, status="observed", observation=_observe(world, target, wait, same_context, owner_fields))
    if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    if CORRUPTION not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if player.shapeshift_form != metamorphosis.FORM:
        return dict(result, status="metamorphosis_required")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    override = spell_override(world, CORRUPTION)
    if override is None or override["spell_id"] != SPELL:
        return dict(result, status="doom_override_unavailable", override=override)
    if target.kind != "unit" or not target.attackable() or not target.alive():
        return dict(result, status="invalid_target")
    if reactions.Reactions(world, reaction_fields).describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    position = target.position()
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, player.combat_reach + target.combat_reach, 0,
                                     RANGE, target.entry)
    cost = play.combat.spell_costs.estimate_action(world, CORRUPTION, unit_start, override)
    result.update(range=bounds, distance_yards=round(distance, 2), cost=cost, base_fury_cost=FURY_COST)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if cost.get("status") == "estimated" and cost.get("sufficient") is False:
        return dict(result, status="insufficient_fury")
    cooldown = play.combat.blocking_cooldown(
        caster, spell_id=SPELL, catalog=world.client_catalog, include_spell_estimates=True)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, CORRUPTION, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != SPELL:
        return dict(result, status="unexpected_variant")
    power = cast.get("power_after")
    result["fury_after_cast"] = power["current"] if power and power["type"] == metamorphosis.FURY_POWER else None
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    play._wait(lambda: not same_context() or auras.observed_change(previous, _effect(world, guid)) is not None,
               max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    current = _effect(world, guid)
    change = auras.observed_change(previous, current)
    result.update(status=change or "aura_unconfirmed",
                  aura_after=auras.reported_aura(current) if current is not None else None)
    if wait and change:
        result["observation"] = _observe(world, target, wait, same_context, owner_fields)
    return result


def execute(world, args, positional, options, unit_start, reaction_fields, owner_fields):
    watch = positional[:1] == ["watch"]
    allowed = {"wait"} if watch else {"preview", "wait", "timeout"}
    if (len(positional) != (2 if watch else 1) or len(args) != len(positional) + len(options)
            or options.keys() - allowed or options.get("preview", "1") != "1"
            or ("preview" in options and "wait" in options)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", DEFAULT_WATCH if watch else 0))
    if not all(math.isfinite(value) for value in (timeout, wait)) or timeout <= 0 or wait < 0 or (watch and wait == 0):
        raise ValueError("doom expects a positive timeout and a nonnegative wait (positive for watch)")
    result = _run(world, positional[-1], "preview" in options, timeout, wait, watch, unit_start, reaction_fields, owner_fields)
    emit_data(world, "doom", result)
