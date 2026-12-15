"""Observe the self-shield, mana returns, and damage buff from Incanter's Ward."""

import math
import time

from wowcli.gameplay import auras
from wowcli.session import emit_data


SPELL = 1463
MANA_RETURN = 113842
DAMAGE_BONUS = 116267
PASSIVE = 118858
COOLDOWN_MARKER = 118859
SETTLE_SECONDS = 0.4
USAGE = "usage: incanters-ward [preview=1] [timeout=SECONDS] [wait=SECONDS] | incanters-ward status"


def _effect(aura, index):
    amounts = aura["effect_amounts"]
    if index < len(amounts) and aura["effect_mask"] & (1 << index):
        value = amounts[index]
        if math.isfinite(value) and value >= 0:
            return value
    return None


def capacity(aura):
    value = _effect(aura, 0)
    return int(value) if value is not None else None


def ward_fields(aura):
    return {"remaining_absorb": capacity(aura), "max_mana_return_pct": _effect(aura, 1)}


def _report(world, spell):
    aura = auras.active_self_aura(world, spell)
    return auras.reported_aura(aura) if aura is not None else None


def _damage_fields(aura):
    return {"aura": aura, "spell_damage_pct": _effect(aura, 0)}


def state(world):
    play, caster = world.play, world.char_guid
    result = {"spell_id": SPELL, "request_sent": False}
    if play.me() is None or world.map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    ward = _report(world, SPELL)
    bonus = _report(world, DAMAGE_BONUS)
    passive = _report(world, PASSIVE)
    return dict(result, status="observed", learned=SPELL in play.known_spells,
                ward=dict(aura=ward, **ward_fields(ward)) if ward is not None else None,
                damage_bonus=_damage_fields(bonus) if bonus is not None else None,
                passive_bonus=dict(_damage_fields(passive), mana_regen_pct=_effect(passive, 1))
                if passive is not None else None,
                cooldown_marker=_report(world, COOLDOWN_MARKER),
                cooldown=play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                        include_spell_estimates=True))


def observe(world, applied, bonus_before, checkpoint, wait, context_status):
    play, log, caster = world.play, world.combat_log, world.char_guid
    guid = str(caster)
    since_ms = int((applied[1] - log.started) * 1000)
    sequence = checkpoint
    initial = minimum = remaining = capacity(applied[2])
    hits, mana = [], []
    end_at, bonus = None, None
    end_reason = "window_elapsed"

    def collect():
        nonlocal sequence, minimum, remaining, end_at, bonus, end_reason
        if status := context_status():
            end_reason = status
            return True
        # The depletion hit can arrive in the same batch as the aura removal.
        watch_damage = end_at is None
        current = auras.observed_aura(play.combat.auras.get(caster, {}), SPELL, caster)
        if current is None or auras.observed_change(applied, current) is not None:
            remaining = None
            if end_at is None:
                end_at = time.monotonic()
                end_reason = "aura_ended"
        elif end_at is None:
            remaining = capacity(current[2])
            if remaining is not None and minimum is not None:
                minimum = min(minimum, remaining)

        for event in log.events:
            if event["sequence"] <= sequence or event["target_guid"] != guid:
                continue
            if (watch_damage and event["type"] == "damage" and event["time_ms"] >= since_ms
                    and event.get("absorbed", 0) > 0):
                hits.append(event)
            if (event["type"] == "energize" and event["spell_id"] == MANA_RETURN
                    and event["source_guid"] == guid and event["power_type"] == 0):
                mana.append(event)
        sequence = log.sequence

        if end_at is not None:
            aura = auras.active_self_aura(world, DAMAGE_BONUS)
            if auras.observed_change(bonus_before, aura) is not None:
                bonus = _damage_fields(auras.reported_aura(aura))
            return time.monotonic() - end_at >= SETTLE_SECONDS
        return False

    play._wait(collect, wait, step=0.05)
    complete = not log.events or log.events[0]["sequence"] <= checkpoint + 1
    return {"end_reason": end_reason, "remaining_absorb": remaining,
            "minimum_capacity_spent": initial - minimum if minimum is not None else None,
            "incoming_absorbed_total": sum(hit["absorbed"] for hit in hits),
            "absorbed_hits": hits, "damage_history_complete": complete,
            "mana_reported": sum(event["amount"] for event in mana) if mana else None, "mana_events": mana,
            "damage_bonus": bonus}


def execute_status(world):
    emit_data(world, "incanters_ward", state(world))
