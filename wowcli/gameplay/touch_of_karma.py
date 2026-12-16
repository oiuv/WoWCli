"""Link a monk's damage shield to an enemy and observe returned damage."""

import math
import time

from wowcli.gameplay import auras, reactions, spell_info, targeting
from wowcli.session import emit_data


SPELL, RETURN_DAMAGE = 122470, 124280
GLYPH, GLYPH_AURA = 1038, 125678
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: touch-of-karma TARGET|@target [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _glyph(world):
    if auras.active_self_aura(world, GLYPH_AURA) is not None:
        return True
    layout = world.play.talent_layout
    return GLYPH in layout.groups[layout.active_group].glyph_ids if layout and layout.active_group is not None else None


def _range(distance, reach, entry, glyph):
    limits = spell_info.range_bounds(distance, reach, 1, {"min": 0.0, "max": 5.0}, entry)
    if glyph is True:
        bound = max(limits["max_distance_exclusive"], 25.0)
        limits.update(max_distance_exclusive=bound, status="in_range" if distance < bound else "too_far")
    elif glyph is None and limits["status"] == "too_far" and distance < 25:
        limits.update(status="glyph_unconfirmed")
    return dict(limits, distance=round(distance, 3))


def _watch(world, caster, guid, shield, previous_return, checkpoint, wait, context_status):
    play, log = world.play, world.combat_log
    source_id, target_id = str(caster), str(guid)
    return_aura = None
    absorbed, ticks = [], []
    shield_active = shield is not None
    end = "window_elapsed"

    def sample():
        nonlocal checkpoint, return_aura, shield_active, end
        if reason := context_status():
            end = reason
            return True
        for event in log.events:
            if event["sequence"] <= checkpoint or event["type"] != "damage":
                continue
            if shield_active and event["target_guid"] == source_id and event["absorbed"] > 0:
                absorbed.append(event)
            if (event["source_guid"] == source_id and event["target_guid"] == target_id
                    and event["spell_id"] == RETURN_DAMAGE and event["method"] == "periodic"):
                ticks.append(event)
        checkpoint = log.sequence

        current = auras.active_self_aura(world, SPELL)
        shield_active = shield_active and current is not None and auras.observed_change(shield, current) is None
        current_return = auras.observed_aura(play.combat.auras.get(guid, {}), RETURN_DAMAGE, caster)
        if auras.observed_change(previous_return, current_return) is not None:
            return_aura = auras.reported_aura(current_return)
        return False

    play._wait(sample, wait, step=0.05)
    return {"end_reason": end, "shield_active": shield_active, "incoming_absorbs": absorbed,
            "return_aura": return_aura, "returned_ticks": ticks,
            "returned_damage": sum(event["amount"] for event in ticks)}


def _cast(world, token, preview, timeout, wait, fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or world.pos is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=unit.entry)
    if guid == caster or unit.kind not in ("unit", "player") or not unit.attackable():
        return dict(result, status="invalid_target")
    if not unit.alive():
        return dict(result, status="target_dead")
    reaction = reactions.Reactions(world, fields).describe(unit)
    if reaction["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    position = unit.position()
    if position is None:
        return dict(result, status="position_unavailable")
    glyph = _glyph(world)
    distance = math.dist(world.pos, position)
    result.update(glyph_active=glyph, expected_absorb_capacity=me.max_health or None,
                  range=_range(distance, me.combat_reach + unit.combat_reach, unit.entry, glyph))
    if preview:
        range_status = result["range"]["status"]
        if range_status != "in_range":
            return dict(result, status="range_unconfirmed" if range_status == "glyph_unconfirmed" else "out_of_range")
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def context_status():
        if world.play is not play or world.char_guid != caster or world.map_id != map_id:
            return "session_changed"
        if play.objs.get(guid) is not unit:
            return "target_left_view"
        return None

    def current_aura(owner, spell):
        return auras.observed_aura(play.combat.auras.get(owner, {}), spell, caster)

    shield_before, mark_before = current_aura(caster, SPELL), current_aura(guid, SPELL)
    return_before = current_aura(guid, RETURN_DAMAGE)
    checkpoint = world.combat_log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if reason := context_status():
        return dict(result, status=reason)
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    shield = mark = None

    def confirmed():
        nonlocal shield, mark
        if context_status():
            return True
        own, other = current_aura(caster, SPELL), current_aura(guid, SPELL)
        if auras.observed_change(shield_before, own) is not None and own[2]["effect_mask"] & 2:
            shield = own
        if auras.observed_change(mark_before, other) is not None and other[2]["effect_mask"] & 1:
            mark = other
        return shield is not None and mark is not None

    play._wait(confirmed, max(0.0, deadline - time.monotonic()), step=0.05)
    if reason := context_status():
        return dict(result, status=reason)
    result["shield"] = auras.reported_aura(shield) if shield is not None else None
    result["target_mark"] = auras.reported_aura(mark) if mark is not None else None
    result["status"] = "applied" if shield and mark else "partially_applied" if shield or mark else "aura_unconfirmed"
    if wait and (shield or mark):
        result["observation"] = _watch(world, caster, guid, shield, return_before, checkpoint, wait, context_status)
    return result


def execute(world, args, positional, options, fields):
    preview = "preview" in options
    if (len(positional) != 1 or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"
            or (preview and "wait" in options)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if not all(math.isfinite(value) for value in (timeout, wait)) or timeout <= 0 or wait < 0:
        raise ValueError(USAGE)
    emit_data(world, "touch_of_karma", _cast(world, positional[0], preview, timeout, wait, fields))
