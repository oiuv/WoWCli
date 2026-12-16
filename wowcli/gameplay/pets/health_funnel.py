"""Heal a warlock's summoned demon and verify the heal and life cost."""

import math
import time

from wowcli.gameplay import auras, combat_log, spell_info
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL, GLYPH_CAST, GLYPH_AURA = 755, 114189, 56238
SOULBURN, SOULBURN_PROTECTION = 74434, 104220
RANGE = {"min": 0.0, "max": 45.0}
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: health-funnel [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _health(unit):
    return {"current": unit.health, "max": unit.max_health}


def _observation(world, pet, spell, previous_protection, empowered, checkpoint, activity, wait, context_status):
    play, log, caster = world.play, world.combat_log, world.char_guid
    owner, recipient = str(caster), str(pet.guid)
    heals, costs = [], []
    protection = None
    end, ended_at = "window_elapsed", None

    def sample():
        nonlocal checkpoint, protection, end, ended_at
        if reason := context_status():
            end = reason
            return True

        for event in log.events:
            if event["sequence"] <= checkpoint or event["source_guid"] != owner or event["spell_id"] != spell:
                continue
            if event["type"] == "heal" and event["target_guid"] == recipient:
                heals.append(event)
            elif event["type"] == "damage" and event["target_guid"] == owner:
                costs.append(event)
        checkpoint = log.sequence

        current = auras.observed_aura(play.combat.auras.get(pet.guid, {}), SOULBURN_PROTECTION, caster)
        if auras.observed_change(previous_protection, current) is not None:
            protection = auras.reported_aura(current)
        if activity is None:
            if heals and (not empowered or protection):
                end = "heal_observed"
                return True
            return False
        if activity.outcome is None:
            return False
        # The last tick can arrive after the channel end.
        now = time.monotonic()
        ended_at = now if ended_at is None else ended_at
        end = activity.outcome
        return now - ended_at >= 0.25

    play._wait(sample, wait, step=0.05)
    return {"end_reason": end, "heals": heals, **combat_log.healing_totals(heals),
            "health_cost_events": costs, "health_spent": sum(event["effective_amount"] for event in costs),
            "soulburn_protection": protection}


def _run(world, preview, timeout, wait, summon_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"requested_spell_id": SPELL, "preview": preview, "request_sent": False}
    if world.char_class != 9:
        return dict(result, status="wrong_class")
    if (me is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    pet_guid = me.u64(summon_field)
    if not pet_guid:
        return dict(result, status="no_summon")
    pet = play.objs.get(pet_guid)
    if pet is None or pet.kind != "unit" or play.controlled_guid() != pet_guid:
        return dict(result, status="summon_unconfirmed", pet_guid=str(pet_guid))
    result.update(pet_guid=str(pet_guid), pet_entry=pet.entry, pet_health_before=_health(pet),
                  player_health_before=_health(me))
    if not pet.alive():
        return dict(result, status="pet_dead")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    pet_pos = pet.position()
    if pet_pos is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, pet_pos)
    limits = spell_info.range_bounds(distance, me.combat_reach + pet.combat_reach, 0, RANGE, pet.entry)
    fallback = {"spell_id": GLYPH_CAST, "override_aura_id": GLYPH_AURA} if auras.active_self_aura(world, GLYPH_AURA) else None
    override = spell_override(world, SPELL) or fallback
    effective = override["spell_id"] if override else SPELL
    soulburn = auras.active_self_aura(world, SOULBURN)
    empowered = bool(soulburn and soulburn[2]["effect_mask"] & 4)
    result.update(spell_id=effective, mode="instant" if effective == GLYPH_CAST else "channel",
                  soulburn_active=empowered, range=limits, distance_yards=round(distance, 2))
    if preview:
        if limits["status"] != "in_range":
            return dict(result, status="out_of_range")
        cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def context_status():
        if world.play is not play or world.char_guid != caster or world.map_id != map_id:
            return "session_changed"
        if me.u64(summon_field) != pet_guid or play.controlled_guid() != pet_guid:
            return "summon_changed"
        if play.objs.get(pet_guid) is not pet:
            return "summon_left_view"
        return None

    checkpoint = world.combat_log.sequence
    deadline = time.monotonic() + timeout
    previous_protection = auras.observed_aura(play.combat.auras.get(pet_guid, {}), SOULBURN_PROTECTION, caster)
    previous_channel = play.cast_control.ended_channel
    cast = world.casts.run(world, SPELL, pet_guid, timeout, check_cooldown=True, fallback_override=fallback)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if reason := context_status():
        return dict(result, status=reason)
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(pet_guid) not in cast["hits"]:
        return dict(result, status="pet_not_hit")

    effective = cast["spell_id"]
    if effective == GLYPH_CAST:
        observed = _observation(world, pet, effective, previous_protection, empowered, checkpoint, None,
                                wait or max(0.0, deadline - time.monotonic()), context_status)
        status = context_status()
        if status is None:
            status = "healed" if observed["effective_amount"] else (
                "no_effective_healing" if observed["heals"] else "heal_unconfirmed")
        return dict(result, status=status, spell_id=effective, mode="instant", observation=observed,
                    pet_health_after=_health(pet), player_health_after=_health(me))

    activity = None

    def channel_started():
        nonlocal activity
        if context_status():
            return True
        for current in (play.cast_control.active, play.cast_control.ended_channel):
            if (current is not None and current is not previous_channel and current.kind == "channel"
                    and current.matches(effective, cast["cast_sequence"])):
                activity = current
                activity.sequence = cast["cast_sequence"]
                return True
        return False

    play._wait(channel_started, max(0.0, deadline - time.monotonic()), step=0.05)
    if reason := context_status():
        return dict(result, status=reason)
    if activity is None:
        return dict(result, status="channel_unconfirmed")
    effect = auras.observed_aura(play.combat.auras.get(pet_guid, {}), SPELL, caster)
    result.update(status=activity.outcome or "channeling", activity=activity.fields(),
                  pet_aura=auras.reported_aura(effect) if effect is not None else None)
    if wait:
        result["observation"] = _observation(world, pet, effective, previous_protection, empowered, checkpoint, activity,
                                             wait, context_status)
        result.update(pet_health_after=_health(pet), player_health_after=_health(me))
    return result


def execute(world, args, positional, options, summon_field):
    preview = "preview" in options
    if (positional or len(args) != len(options) or options.keys() - {"preview", "timeout", "wait"}
            or options.get("preview", "1") != "1" or (preview and "wait" in options)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if not all(math.isfinite(value) for value in (timeout, wait)) or timeout <= 0 or wait < 0:
        raise ValueError(USAGE)
    emit_data(world, "health_funnel", _run(world, preview, timeout, wait, summon_field))
