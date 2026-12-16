"""Confirm a Destruction Warlock's Shadowburn and its resource results."""

import math
import time

from wowcli.gameplay import auras, reactions, spell_info, targeting
from wowcli.session import emit_data


SPELL, MARK, MANA_RETURN = 17877, 29341, 125882
BURNING_EMBERS, EMBER_SLOT, EMBER_UNITS = 14, 3, 10
REFUND_UNITS = 2 * EMBER_UNITS
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: shadowburn TARGET [preview=1] [timeout=SECONDS]"


def _resources(unit, fields):
    power, maximum = fields
    return {"mana": unit.fields.get(power), "max_mana": unit.fields.get(maximum),
            "ember_units": unit.fields.get(power + EMBER_SLOT),
            "max_ember_units": unit.fields.get(maximum + EMBER_SLOT)}


def _delta(after, before):
    return after - before if after is not None and before is not None else None


def _follow(world, target, fields, before, cast, checkpoint, started, deadline, same_context):
    play, caster = world.play, str(world.char_guid)
    me = play.me()
    guid = str(target.guid)
    release = cast.get("power_after")
    after_cost = release["current"] if release and release["type"] == BURNING_EMBERS else None
    maximum = before["max_ember_units"]
    expected_refund = min(REFUND_UNITS, maximum - after_cost) if maximum is not None and after_cost is not None else None
    victims = {hit: play.objs.get(int(hit)) for hit in cast["hits"] if hit != caster}
    damage, kills = {}, {}
    mana_return = mark = settled_since = None

    def target_state(hit):
        unit = target if hit == guid else victims[hit]
        if hit in kills or (hit in damage and damage[hit]["overkill"] > 0):
            return "dead"
        if unit is None or play.objs.get(int(hit)) is not unit:
            return "not_visible"
        return "alive" if unit.alive() else "dead"

    def observed():
        nonlocal mana_return, mark, settled_since
        if not same_context():
            return True
        for event in world.combat_log.events:
            if event["sequence"] <= checkpoint:
                continue
            source, victim = event["source_guid"], event["target_guid"]
            if victim in victims:
                if event["type"] == "kill":
                    kills.setdefault(victim, event)
                elif (event["type"] == "damage" and event["method"] == "spell"
                      and source == caster and event["spell_id"] == SPELL):
                    damage.setdefault(victim, event)
            elif (source == victim == caster and event["type"] == "energize"
                  and event["spell_id"] == MANA_RETURN and event["power_type"] == 0):
                mana_return = mana_return or event
        if mark is None and guid in victims:
            effect = auras.observed_aura(play.combat.auras.get(target.guid, {}), MARK, world.char_guid)
            if effect is not None and effect[1] >= started:
                mark = auras.reported_aura(effect)

        if mana_return is None and any(target_state(hit) != "dead" for hit in victims):
            return False
        now = time.monotonic()
        settled_since = now if settled_since is None else settled_since
        # The death, aura and power packets can arrive on different updates.
        return now - settled_since >= 0.35

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return {"status": "session_changed"}
    observed()
    after = _resources(me, fields)
    ember_change = _delta(after["ember_units"], after_cost)
    deaths = sorted(hit for hit in victims if target_state(hit) == "dead")
    ember_gain = (bool(deaths) and expected_refund is not None and expected_refund > 0
                  and ember_change is not None and ember_change >= expected_refund)
    if mana_return is not None:
        status = "mana_and_ember_gain_observed" if ember_gain else "mana_return_observed"
    elif ember_gain:
        status = "ember_gain_observed"
    elif deaths:
        status = "death_refund_unconfirmed"
    else:
        status = "followup_unconfirmed"
    return {
        "status": status, "after": after, "ember_units_after_cost": after_cost,
        "ember_units_gained_after_cost": ember_change,
        "mana_delta": _delta(after["mana"], before["mana"]),
        "target_state": target_state(guid), "death_target_guids": deaths,
        "mark": mark, "damage": damage.get(guid), "kill": kills.get(guid),
        "mana_return": mana_return,
    }


def _run(world, token, preview, timeout, fields, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if (me is None or map_id is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    guid = targeting.resolve(world, token)
    target = play.objs.get(guid)
    if target is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=target.entry, target_health=target.health,
                  target_max_health=target.max_health)
    if target.kind != "unit" or not target.attackable():
        return dict(result, status="invalid_target")
    if not target.alive():
        return dict(result, status="target_dead")
    if reactions.Reactions(world, reaction_fields).describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    if not target.max_health or not target.health:
        return dict(result, status="target_health_unavailable")
    if target.health >= target.max_health // 5:
        return dict(result, status="above_execute_threshold")

    position = target.position()
    if position is None or world.pos is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, me.combat_reach + target.combat_reach, 0,
                                     {"min": 0.0, "max": 40.0}, target.entry)
    before = _resources(me, fields)
    result.update(distance_yards=round(distance, 2), range=bounds, before=before, expected_ember_cost=EMBER_UNITS)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if before["ember_units"] is not None and before["ember_units"] < EMBER_UNITS:
        return dict(result, status="insufficient_embers")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    checkpoint = world.combat_log.sequence
    started = time.monotonic()
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    result["primary_hit"] = str(guid) in cast["hits"]
    if all(hit == str(caster) for hit in cast["hits"]):
        return dict(result, status="target_not_hit")
    return dict(result, **_follow(world, target, fields, before, cast, checkpoint,
                                  started, started + timeout, same_context))


def execute(world, args, positional, options, fields, reaction_fields):
    if (len(positional) != 1 or len(args) != 1 + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("shadowburn timeout must be finite and positive")
    emit_data(world, "shadowburn", _run(world, positional[0], "preview" in options, timeout, fields, reaction_fields))
