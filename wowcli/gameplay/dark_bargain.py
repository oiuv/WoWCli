"""Track Dark Bargain's protection and the damage repaid afterward."""

import math
import time

from wowcli.gameplay import auras
from wowcli.session import emit_data


SPELL, REPAYMENT = 110913, 110914
REPAYMENT_PERCENT = 50
DEFAULT_TIMEOUT = 5.0
SETTLE_SECONDS = 0.4
USAGE = "usage: dark-bargain [preview=1] [timeout=SECONDS] [wait=SECONDS] | dark-bargain status [wait=SECONDS]"


def _state(world):
    shield = auras.active_self_aura(world, SPELL)
    debt = auras.active_self_aura(world, REPAYMENT)
    return {"phase": "protected" if shield is not None else "repaying" if debt is not None else "inactive",
            "shield": auras.reported_aura(shield) if shield is not None else None,
            "repayment_aura": auras.reported_aura(debt) if debt is not None else None}


def _observe(world, shield, previous_debt, checkpoint, wait, same_context):
    play, log, caster = world.play, world.combat_log, world.char_guid
    guid = str(caster)
    start_ms = int((shield[1] - log.started) * 1000) if shield is not None else None
    shield_end, last_protected = None, None
    debt = previous_debt if shield is None else None
    debt_start = checkpoint if debt is not None else None
    debt_end = None
    protected_hits, repayments = [], []
    history_complete = True
    end = "window_elapsed"

    def aura_update(slots):
        nonlocal shield_end, last_protected, debt, debt_start, debt_end
        if not same_context():
            return
        if shield is not None and shield_end is None:
            current = auras.observed_aura(slots, SPELL, caster)
            if current is None or auras.observed_change(shield, current) is not None:
                shield_end, last_protected = time.monotonic(), log.sequence
        current = auras.observed_aura(slots, REPAYMENT, caster)
        if debt is None and shield_end is not None and auras.observed_change(previous_debt, current) is not None:
            debt, debt_start = current, log.sequence
        elif debt is not None and debt_end is None:
            if current is None or auras.observed_change(debt, current) is not None:
                debt_end = time.monotonic()

    def collect():
        nonlocal checkpoint, history_complete, end
        if not same_context():
            end = "session_changed"
            return True
        history_complete &= not log.events or log.events[0]["sequence"] <= checkpoint + 1
        for row in log.events:
            sequence = row["sequence"]
            if sequence <= checkpoint or row["target_guid"] != guid or row["type"] != "damage":
                continue
            if row["spell_id"] == REPAYMENT and row["method"] == "periodic" and row["source_guid"] == guid:
                if debt_start is not None and sequence > debt_start:
                    repayments.append(row)
            elif start_ms is not None and row["time_ms"] >= start_ms:
                if last_protected is None or sequence <= last_protected:
                    protected_hits.append(row)
        checkpoint = log.sequence
        settled_at = debt_end if debt is not None else shield_end
        if settled_at is not None and time.monotonic() - settled_at >= SETTLE_SECONDS:
            end = "repayment_ended" if debt_end is not None else "shield_ended"
            return True
        return False

    prior_observer = play.self_aura_observer
    play.self_aura_observer = aura_update
    try:
        aura_update(play.combat.auras.get(caster, {}))
        play._wait(collect, wait, step=0.05)
    finally:
        play.self_aura_observer = prior_observer

    return {"end_reason": end, "shield_ended": shield_end is not None, "protected_hits": protected_hits,
            "absorbed_during_protection": sum(row["absorbed"] for row in protected_hits),
            "repayment_aura_observed": debt is not None, "repayment_ticks": repayments,
            "repayment_damage_taken": sum(row["effective_amount"] for row in repayments),
            "combat_history_complete": history_complete}


def _run(world, status_only, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False,
              "base_shield_seconds": 8, "base_repayment_seconds": 8, "repayment_percent": REPAYMENT_PERCENT}
    if me is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    shield = auras.active_self_aura(world, SPELL)
    debt = auras.active_self_aura(world, REPAYMENT)
    if status_only:
        if wait and (shield is not None or debt is not None):
            result["observation"] = _observe(world, shield, debt, world.combat_log.sequence, wait, same_context)
            if not same_context():
                return dict(result, status="session_changed")
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="observed", cooldown=cooldown, **_state(world))

    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    if shield is not None:
        return dict(result, status="already_protected", **_state(world))
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=preview)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready", **_state(world))

    started, checkpoint = time.monotonic(), world.combat_log.sequence
    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def applied():
        nonlocal shield
        if not same_context():
            return True
        shield = auras.active_self_aura(world, SPELL)
        return shield is not None and shield[1] >= started

    play._wait(applied, max(0.0, started + timeout - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    if shield is None or shield[1] < started:
        return dict(result, status="shield_unconfirmed")
    result["applied_shield"] = auras.reported_aura(shield)
    if wait:
        result["observation"] = _observe(world, shield, debt, checkpoint, wait, same_context)
        if not same_context():
            return dict(result, status="session_changed")
    return dict(result, status="applied", **_state(world))


def execute(world, args, positional, options):
    preview = "preview" in options
    if (positional not in ([], ["status"]) or (positional and options.keys() - {"wait"})
            or len(args) != len(positional) + len(options) or options.keys() - {"preview", "timeout", "wait"}
            or options.get("preview", "1") != "1" or (preview and "wait" in options)):
        raise ValueError(USAGE)
    timeout, wait = float(options.get("timeout", DEFAULT_TIMEOUT)), float(options.get("wait", 0))
    if not all(map(math.isfinite, (timeout, wait))) or timeout <= 0 or wait < 0:
        raise ValueError("dark-bargain requires a positive timeout and a nonnegative wait")
    emit_data(world, "dark_bargain", _run(world, bool(positional), preview, timeout, wait))
