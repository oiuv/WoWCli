"""Inspect and maintain an Affliction Warlock's three core damage-over-time spells."""

import math
import time

from wowcli.gameplay import auras, reactions, specializations, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


AFFLICTION = 265
DOTS = {"agony": (980, 980), "corruption": (172, 146739), "unstable-affliction": (30108, 30108)}
RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 12.0
DEFAULT_REFRESH = 3.0
USAGE = ("usage: affliction-dots TARGET [dot=NAME] [refresh=SECONDS] [preview=1] [timeout=SECONDS] | "
         "affliction-dots status TARGET [dot=NAME] [wait=SECONDS]")


def _active(world, guid, name):
    slots = world.play.combat.auras.get(guid, {})
    aura = auras.observed_aura(slots, DOTS[name][1], world.char_guid)
    return aura if aura is not None and auras.reported_aura(aura)["remaining_ms"] != 0 else None


def _plan_entry(world, guid, name, refresh):
    spell, aura_spell = DOTS[name]
    effect = _active(world, guid, name)
    aura = auras.reported_aura(effect) if effect is not None else None
    if spell not in world.play.known_spells:
        action = "not_learned" if world.play.spellbook_seen else "spellbook_unavailable"
    elif aura is None:
        action = "apply"
    elif aura["remaining_ms"] is not None and aura["remaining_ms"] <= refresh * 1000:
        action = "refresh"
    else:
        action = "keep"
    return {"dot": name, "spell_id": spell, "aura_spell_id": aura_spell, "action": action, "aura": aura}


def _change(previous, current, sent_at):
    if current is None or current[1] < sent_at:
        return None
    if previous is None:
        return "applied"
    remaining = current[2]["remaining_ms"]
    prior_remaining = previous[2]["remaining_ms"]
    if remaining is None or prior_remaining is None:
        return None
    # Agony reports stack changes during ordinary ticks. A refresh extends the expiration.
    later = current[1] + remaining / 1000
    earlier = previous[1] + prior_remaining / 1000
    return "refreshed" if later > earlier + 0.1 else None


def _observe_ticks(world, guid, names, wait, valid_context):
    log, caster = world.combat_log, world.char_guid
    periodic_spells = tuple(DOTS[name][1] for name in names)
    target = {str(guid)}
    previous = log.sequence
    damage = []

    def observe():
        nonlocal previous
        if not valid_context():
            return True
        for spell in periodic_spells:
            damage.extend(log.spell_damage_since(caster, spell, previous, targets=target, method="periodic"))
        previous = log.sequence
        return False

    world.play._wait(observe, wait, step=0.1)
    return sorted(damage, key=lambda row: row["sequence"])


def _cast(world, target, entry, deadline, unit_start, valid_target):
    play, caster, guid = world.play, world.char_guid, target.guid
    name, spell = entry["dot"], entry["spell_id"]
    override = spell_override(world, spell)
    if override is not None and override["spell_id"] != entry["aura_spell_id"]:
        return dict(entry, status="unexpected_variant", override=override)
    effective = override["spell_id"] if override is not None else spell

    def blocking():
        return play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                             include_spell_estimates=True)

    cooldown = blocking()
    if cooldown and cooldown.get("global_cooldown"):
        play._wait(lambda: not valid_target() or blocking() is None,
                   max(0.0, deadline - time.monotonic()), step=0.05)
        cooldown = blocking()
    if not valid_target():
        return dict(entry, status="target_unavailable")
    if time.monotonic() >= deadline:
        return dict(entry, status="timed_out")
    if cooldown:
        return dict(entry, status="cooldown", cooldown=cooldown)
    cost = play.combat.spell_costs.estimate_action(world, spell, unit_start, override)
    entry["cost"] = cost
    if cost.get("status") == "estimated" and cost.get("sufficient") is False:
        return dict(entry, status="insufficient_power")

    previous = _active(world, guid, name)
    sent_at = time.monotonic()
    cast = world.casts.run(world, spell, guid, max(0.0, deadline - sent_at), check_cooldown=True)
    entry.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not valid_target():
        return dict(entry, status="target_unavailable")
    if cast["status"] != "executed":
        return dict(entry, status=cast["status"])
    if cast["spell_id"] != effective:
        return dict(entry, status="unexpected_variant")
    if str(guid) not in cast["hits"]:
        return dict(entry, status="target_not_hit")

    play._wait(lambda: not valid_target() or _change(previous, _active(world, guid, name), sent_at) is not None,
               max(0.0, deadline - time.monotonic()), step=0.05)
    if not valid_target():
        return dict(entry, status="target_unavailable")
    current = _active(world, guid, name)
    status = _change(previous, current, sent_at) or "aura_unconfirmed"
    return dict(entry, status=status, aura_after=auras.reported_aura(current) if current is not None else None)


def _run(world, token, names, read_only, preview, refresh, timeout, wait, unit_start, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"preview": preview, "request_sent": False}
    if player is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    guid = targeting.resolve(world, token)
    target = play.objs.get(guid)
    if target is None or target.kind not in ("unit", "player"):
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=target.entry,
                  aura_baseline_received=guid in play.combat.complete_auras)

    def visible_target():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player and play.objs.get(guid) is target)

    def valid_target():
        return visible_target() and target.alive()

    if read_only:
        damage = _observe_ticks(world, guid, names, wait, visible_target) if wait else []
        effects = [_plan_entry(world, guid, name, refresh) for name in names] if visible_target() else []
        return dict(result, status="observed" if visible_target() else "target_unavailable",
                    effects=effects, periodic_damage=damage, observation_seconds=wait)

    if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    specialization = specializations.active_specialization(play.talent_layout)
    if specialization != AFFLICTION:
        return dict(result, status="affliction_required" if specialization else "specialization_unavailable")
    if target.kind != "unit" or not target.alive() or not target.attackable():
        return dict(result, status="invalid_target")
    if reactions.Reactions(world, reaction_fields).describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    position = target.position()
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, player.combat_reach + target.combat_reach, 0, RANGE, target.entry)
    result.update(range=bounds, distance_yards=round(distance, 2), refresh_seconds=refresh)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")

    plan = [_plan_entry(world, guid, name, refresh) for name in names]
    result["effects"] = plan
    if all(row["action"] in ("not_learned", "spellbook_unavailable") for row in plan):
        return dict(result, status=plan[0]["action"])
    if not any(row["action"] in ("apply", "refresh") for row in plan):
        return dict(result, status="maintained")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    if preview:
        return dict(result, status="ready")

    deadline = time.monotonic() + timeout
    steps = []
    result["steps"] = steps
    changed = False
    for name in names:
        row = _plan_entry(world, guid, name, refresh)
        if row["action"] not in ("apply", "refresh"):
            steps.append(dict(row, status=row["action"], request_sent=False))
            continue
        step = _cast(world, target, row, deadline, unit_start, valid_target)
        steps.append(step)
        result["request_sent"] |= step.get("request_sent", False)
        if step["status"] not in ("applied", "refreshed"):
            return dict(result, status="partial" if changed else step["status"])
        changed = True
    return dict(result, status="updated" if changed else "maintained",
                effects_after=[_plan_entry(world, guid, name, refresh) for name in names])


def execute(world, args, positional, options, unit_start, reaction_fields):
    read_only = positional[:1] == ["status"]
    allowed = {"dot", "wait"} if read_only else {"dot", "refresh", "preview", "timeout"}
    if (len(positional) != (2 if read_only else 1) or len(args) != len(positional) + len(options)
            or options.keys() - allowed or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    dot = options.get("dot")
    if dot is not None and dot not in DOTS:
        raise ValueError("dot must be agony, corruption or unstable-affliction")
    names = (dot,) if dot is not None else tuple(DOTS)
    refresh = float(options.get("refresh", DEFAULT_REFRESH))
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if (not all(math.isfinite(value) for value in (refresh, timeout, wait))
            or refresh < 0 or wait < 0 or timeout <= 0):
        raise ValueError("refresh and wait must be nonnegative and timeout must be positive")
    result = _run(world, positional[-1], names, read_only, "preview" in options,
                  refresh, timeout, wait, unit_start, reaction_fields)
    emit_data(world, "affliction_dots", result)
