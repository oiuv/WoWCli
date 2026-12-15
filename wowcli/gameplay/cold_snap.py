"""Cast Cold Snap and verify its heal and server-confirmed cooldown clears."""

import math
import time

from wowcli.gameplay import auras, ice_block
from wowcli.session import emit_data


SPELL = 11958
RESET_SPELLS = (ice_block.SPELL, 122, 120)
BASE_HEAL_PCT = 30
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: cold-snap [preview=1] [timeout=SECONDS]"


def _health(unit):
    return {"current": unit.health, "maximum": unit.max_health or None}


def _timer(combat, guid, spell):
    snapshot = combat.cooldown_snapshot(guid, spell_id=spell)
    observed, estimated = snapshot["observed"], snapshot["estimated_spells"]
    if observed:
        return dict(observed[0], estimated=False)
    return dict(estimated[0], estimated=True) if estimated else None


def _cooldown_results(combat, guid, before, cleared):
    return [{"spell_id": spell, "before": timer, "after": _timer(combat, guid, spell),
             "status": ("reset" if timer is not None else "clear_confirmed") if spell in cleared else "unconfirmed"}
            for spell, timer in before.items()]


def _heal(log, guid, checkpoint):
    return next((row for row in reversed(log.events)
                 if row["sequence"] > checkpoint and row["type"] == "heal" and row["spell_id"] == SPELL
                 and row["source_guid"] == row["target_guid"] == str(guid)), None)


def _hypothermia(world):
    aura = auras.active_self_aura(world, ice_block.HYPOTHERMIA)
    return auras.reported_aura(aura) if aura is not None else None


def _run(world, preview, timeout):
    play, guid, map_id = world.play, world.char_guid, world.map_id
    unit = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if (unit is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != guid):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    combat, log = play.combat, world.combat_log
    health_before = _health(unit)
    before = {spell: _timer(combat, guid, spell) for spell in RESET_SPELLS}
    result.update(base_heal_pct=BASE_HEAL_PCT, health_before=health_before, hypothermia=_hypothermia(world))
    if preview:
        result["reset_targets"] = [{"spell_id": spell, "active_cooldown": timer} for spell, timer in before.items()]
        cooldown = combat.blocking_cooldown(guid, spell_id=SPELL, catalog=world.client_catalog,
                                            include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == guid and world.map_id == map_id
                and play.me() is unit and play.pending_worldport is None)

    cooldown_checkpoint, log_checkpoint = combat.cooldown_clear_sequence, log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    healed, cleared = None, set()
    full_health = health_before["current"] == health_before["maximum"]
    settle = time.monotonic() + 0.3

    def observed():
        nonlocal healed, cleared
        if not same_context():
            return True
        healed = _heal(log, guid, log_checkpoint)
        cleared = combat.cleared_since(guid, cooldown_checkpoint)
        return before.keys() <= cleared and (healed is not None or (full_health and time.monotonic() >= settle))

    play._wait(observed, max(0., deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    health_after = _health(unit)
    stayed_full = full_health and health_after["current"] == health_after["maximum"]
    healing_status = "observed" if healed is not None else "full_health" if stayed_full else "unconfirmed"
    status = "confirmed" if before.keys() <= cleared and healing_status != "unconfirmed" else "effects_unconfirmed"
    return dict(result, status=status, health_after=health_after, healing_status=healing_status,
                heal=healed, cooldowns=_cooldown_results(combat, guid, before, cleared),
                hypothermia=_hypothermia(world))


def execute(world, args, positional, options):
    if positional or len(args) != len(options) or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1":
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("cold-snap requires a finite positive timeout")
    emit_data(world, "cold_snap", _run(world, "preview" in options, timeout))
