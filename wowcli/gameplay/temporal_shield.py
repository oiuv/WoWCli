"""Observe the damage window and subsequent Temporal Ripples healing."""

import time

from wowcli.gameplay import auras
from wowcli.session import emit_data


SPELL = 115610
RIPPLES = 115611
# Build 18414 SpellEffect rows for Temporal Shield.
BASE_EFFECTS = {"base_damage_reduction_pct": 15, "base_recovery_pct": 100}
EXPECTED_TICKS = 3
SETTLE_SECONDS = 0.5
USAGE = "usage: temporal-shield [preview=1] [timeout=SECONDS] [wait=SECONDS] | temporal-shield status"


def _reported(world, spell):
    current = auras.active_self_aura(world, spell)
    return auras.reported_aura(current) if current is not None else None


def execute_status(world):
    play, guid = world.play, world.char_guid
    result = {"spell_id": SPELL, "request_sent": False, **BASE_EFFECTS}
    if play.me() is None or world.map_id is None or play.pending_worldport is not None:
        emit_data(world, "temporal_shield", dict(result, status="unavailable"))
        return
    cooldown = play.combat.blocking_cooldown(guid, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    emit_data(world, "temporal_shield", dict(result, status="observed", learned=SPELL in play.known_spells,
                                              shield=_reported(world, SPELL), ripples=_reported(world, RIPPLES),
                                              cooldown=cooldown))


def observe(world, applied, previous_ripples, checkpoint, wait, context_status):
    play, log, caster = world.play, world.combat_log, world.char_guid
    guid = str(caster)
    start_ms = int((applied[1] - log.started) * 1000)
    sequence = checkpoint
    history_complete = True
    shield_end, shield_end_sequence = None, None
    ripples, ripples_sequence, ripples_end = None, None, None
    damage, heals = [], []
    reason = "window_elapsed"

    def observe_auras(slots):
        nonlocal shield_end, shield_end_sequence, ripples, ripples_sequence, ripples_end
        if context_status():
            return
        guard = auras.observed_aura(slots, SPELL, caster)
        if shield_end is None and (guard is None or auras.observed_change(applied, guard) is not None):
            shield_end, shield_end_sequence = time.monotonic(), log.sequence
        current = auras.observed_aura(slots, RIPPLES, caster)
        if ripples is None and shield_end is not None and auras.observed_change(previous_ripples, current):
            ripples, ripples_sequence = current, log.sequence
        elif ripples is not None and ripples_end is None:
            if current is None or auras.observed_change(ripples, current) is not None:
                ripples_end = time.monotonic()

    def collect():
        nonlocal sequence, history_complete, reason
        if status := context_status():
            reason = status
            return True
        history_complete &= not log.events or log.events[0]["sequence"] <= sequence + 1
        for event in log.events:
            serial = event["sequence"]
            if serial <= sequence or event["target_guid"] != guid:
                continue
            if (event["type"] == "damage" and event["time_ms"] >= start_ms and event["source_guid"] != guid
                    and (shield_end_sequence is None or serial <= shield_end_sequence)):
                damage.append(event)
            if (ripples_sequence is not None and serial > ripples_sequence and event["type"] == "heal"
                    and event["spell_id"] == RIPPLES and event["method"] == "periodic" and event["source_guid"] == guid):
                heals.append(event)
        sequence = log.sequence

        if len(heals) >= EXPECTED_TICKS:
            reason = "recovery_complete"
            return True
        settled_at = ripples_end if ripples is not None else shield_end
        if settled_at is not None and time.monotonic() - settled_at >= SETTLE_SECONDS:
            reason = "ripples_ended" if ripples_end is not None else "shield_ended"
            return True
        return False

    play.temporal_shield_observer = observe_auras
    try:
        observe_auras(play.combat.auras.get(caster, {}))
        play._wait(collect, wait, step=0.05)
    finally:
        play.temporal_shield_observer = None

    return {"observation_end": reason, "shield_ended": shield_end is not None,
            "damage_events": damage, "damage_taken": sum(hit.get("effective_amount", 0) for hit in damage),
            "ripples": auras.reported_aura(ripples) if ripples is not None else None, "healing_ticks": heals,
            "reported_healing": sum(tick["amount"] for tick in heals),
            "effective_healing": sum(tick["effective_amount"] for tick in heals),
            "overheal": sum(tick["overheal"] for tick in heals), "combat_history_complete": history_complete}
