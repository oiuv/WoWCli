"""Control an undead or demon and verify the realm's charm and action bar."""

import math
import time

from wowcli.gameplay import auras, spell_info, targeting
from wowcli.gameplay.pets import orders
from wowcli.session import emit_data


SPELLS = {"control-undead": (111673, 6), "enslave-demon": (1098, 3)}
RANGE = {"min": 0.0, "max": 30.0}
DEFAULT_TIMEOUT = 7.0


def _aura(play, guid, spell, caster):
    observed = auras.observed_aura(play.combat.auras.get(guid, {}), spell, caster)
    if observed is not None:
        row = auras.reported_aura(observed)
        if row["remaining_ms"] != 0:
            return row
    return None


def _current(play, me, spell, charm_field):
    guid = me.u64(charm_field)
    if not guid:
        return {"status": "inactive"}
    result = {"creature_guid": str(guid)}
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "unit":
        return dict(result, status="charm_not_visible")
    aura = _aura(play, guid, spell, me.guid)
    return dict(result, status="controlled" if aura else "effect_unconfirmed",
                creature_entry=unit.entry, aura=aura,
                control_bar_observed=play.control_bar is not None and play.control_bar.owner == guid)


def _run(world, verb, token, preview, timeout, charm_field, charmed_by_field, summon_field, level_field):
    spell, creature_type = SPELLS[verb]
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": spell, "preview": preview, "request_sent": False}

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    if me is None or map_id is None or not same_session() or play.vehicle:
        return dict(result, status="unavailable")
    if token == "status":
        return dict(result, **_current(play, me, spell, charm_field))
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")

    if token == "release":
        state = _current(play, me, spell, charm_field)
        if state["status"] != "controlled":
            return dict(result, **state)
        result["creature_guid"] = state["creature_guid"]
        guid = int(state["creature_guid"])
        unit = play.objs.get(guid)
        if unit.u64(charmed_by_field) != caster:
            return dict(result, status="ownership_unconfirmed")

        def released():
            return (not same_session()
                    or (me.u64(charm_field) != guid and _aura(play, guid, spell, caster) is None
                        and (play.control_bar is None or play.control_bar.owner != guid)))

        play.pet_action(guid, orders.ABANDON)
        confirmed = play._wait(released, timeout, step=0.05)
        if not same_session():
            return dict(result, status="session_changed", request_sent=True)
        return dict(result, status="released" if confirmed else "release_unconfirmed", request_sent=True)

    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if me.u64(charm_field):
        return dict(result, status="already_controlling")
    if me.u64(summon_field):
        return dict(result, status="active_summon")
    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "unit":
        return dict(result, status="target_not_visible")
    result.update(creature_guid=str(guid), creature_entry=unit.entry, creature_level=unit.u32(level_field))
    template = world.quest_discovery.creature(world, unit.entry) or {}
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not unit:
        return dict(result, status="target_left_view")
    if not unit.alive():
        return dict(result, status="target_dead")
    if not unit.attackable() or unit.u64(charmed_by_field):
        return dict(result, status="invalid_target")
    actual_type = template.get("type")
    result.update(creature_name=template.get("name"), creature_type=actual_type)
    if actual_type and actual_type != creature_type:
        return dict(result, status="invalid_creature_type")
    if (position := unit.position()) is None or world.pos is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, me.combat_reach + unit.combat_reach, 0, RANGE, unit.entry)
    result.update(distance_yards=round(distance, 2), range=bounds)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                            include_spell_estimates=preview)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready" if actual_type else "creature_type_unconfirmed")

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    def controlled():
        if not same_session() or play.objs.get(guid) is not unit:
            return True
        state = _current(play, me, spell, charm_field)
        return (state.get("creature_guid") == str(guid) and state["status"] == "controlled"
                and state["control_bar_observed"] and unit.u64(charmed_by_field) == caster)

    if not controlled():
        play._wait(controlled, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not unit:
        return dict(result, status="target_left_view")
    if not controlled():
        return dict(result, status="control_unconfirmed", observed=_current(play, me, spell, charm_field))
    return {**result, **_current(play, me, spell, charm_field)}


def execute(world, verb, args, positional, options, charm_field, charmed_by_field, summon_field, level_field):
    usage = f"usage: {verb} TARGET [preview=1] [timeout=SECONDS] | {verb} status | {verb} release [timeout=SECONDS]"
    if (len(positional) != 1 or len(args) != 1 + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(usage)
    token = positional[0]
    if (token == "status" and options) or (token == "release" and "preview" in options):
        raise ValueError(usage)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(usage)
    emit_data(world, "creature_charm", _run(world, verb, token, "preview" in options, timeout,
                                           charm_field, charmed_by_field, summon_field, level_field))
