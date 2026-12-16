"""Apply Twilight Ward and observe its capacity and incoming damage schools."""

import math
import time

from wowcli.gameplay import auras, damage_shields, metamorphosis
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL = 6229
META_SPELL = 104048
SET_SPELL, META_SET_SPELL = 131623, 131624
SCHOOLS = {SPELL: 0x22, META_SPELL: 0x22, SET_SPELL: 0x7E, META_SET_SPELL: 0x7E}
FURY_SPELLS = {META_SPELL, META_SET_SPELL}
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: twilight-ward status | twilight-ward [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _active(world, since=None):
    observed = (auras.active_self_aura(world, spell) for spell in SCHOOLS)
    active = [effect for effect in observed if effect is not None and (since is None or effect[1] >= since)]
    return max(active, key=lambda effect: effect[1], default=None)


def _ward(effect):
    if effect is None:
        return None
    aura = auras.reported_aura(effect)
    return dict(aura, remaining_absorb=damage_shields.remaining_absorb(aura, 0),
                school_mask=SCHOOLS[aura["spell_id"]])


def _watch(world, applied, checkpoint, wait, same_context):
    log, caster = world.combat_log, str(world.char_guid)
    school = SCHOOLS[applied[2]["spell_id"]]
    since_ms = int((applied[1] - log.started) * 1000)
    hits, active, reason = [], applied, "window_elapsed"

    def collect():
        nonlocal checkpoint, active, reason
        if not same_context():
            reason = "session_changed"
            return True
        # The packet that removes a depleted ward can arrive with its final hit.
        for row in log.events:
            if (row["sequence"] > checkpoint and row["time_ms"] >= since_ms
                    and row["type"] == "damage" and row["target_guid"] == caster):
                incoming = row.get("school_mask")
                hits.append(dict(row, covered_school=bool(incoming & school) if incoming else None))
        checkpoint = log.sequence
        active = auras.active_self_aura(world, applied[2]["spell_id"])
        if active is None or auras.observed_change(applied, active) is not None:
            reason = "ward_ended" if active is None else "ward_replaced"
            return True
        return False

    world.play._wait(collect, wait, step=0.05)
    return {"hits": hits, "matching_school_absorbed": sum(row["absorbed"] for row in hits if row["covered_school"]),
            "ward_after": _ward(active), "end_reason": reason}


def _run(world, status_only, preview, timeout, wait, unit_start):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"requested_spell_id": SPELL, "preview": preview, "request_sent": False}
    if me is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    override = spell_override(world, SPELL)
    spell = override["spell_id"] if override else SPELL
    if spell not in SCHOOLS:
        return dict(result, status="unexpected_variant", override=override)
    active = _active(world)
    cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                             include_spell_estimates=status_only or preview)
    result.update(spell_id=spell, school_mask=SCHOOLS[spell], ward=_ward(active), cooldown=cooldown,
                  form="metamorphosis" if me.shapeshift_form == metamorphosis.FORM else "normal")
    if status_only:
        return dict(result, status="active" if active is not None else "inactive")
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    if cooldown is not None:
        return dict(result, status="cooldown")
    cost = play.combat.spell_costs.estimate_action(world, SPELL, unit_start, override)
    result["cost"] = cost
    if cost.get("status") == "estimated" and cost.get("sufficient") is False:
        return dict(result, status="insufficient_power")
    if preview:
        return dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    fury_field = unit_start + 0x01A + metamorphosis.FURY_SLOT
    fury_before = me.fields.get(fury_field, 0) if spell in FURY_SPELLS else None
    started, checkpoint = time.monotonic(), world.combat_log.sequence
    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def applied():
        nonlocal active
        if not same_context():
            return True
        active = _active(world, started)
        return active is not None

    play._wait(applied, max(0.0, started + timeout - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    if active is None:
        return dict(result, status="ward_unconfirmed")
    power = cast.get("power_after")
    after_cast = power["current"] if power and power["type"] == metamorphosis.FURY_POWER else None
    result.update(ward=_ward(active), fury_before=fury_before, fury_after_cast=after_cast)
    if wait:
        result["incoming"] = _watch(world, active, checkpoint, wait, same_context)
        if not same_context():
            return dict(result, status="session_changed")
    return dict(result, status="applied")


def execute(world, args, positional, options, unit_start):
    if (positional not in ([], ["status"]) or (positional and options) or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"
            or ("preview" in options and "wait" in options)):
        raise ValueError(USAGE)
    timeout, wait = float(options.get("timeout", DEFAULT_TIMEOUT)), float(options.get("wait", 0))
    if not all(map(math.isfinite, (timeout, wait))) or timeout <= 0 or wait < 0:
        raise ValueError("twilight-ward requires a positive timeout and a nonnegative wait")
    result = _run(world, bool(positional), "preview" in options, timeout, wait, unit_start)
    emit_data(world, "twilight_ward", result)
