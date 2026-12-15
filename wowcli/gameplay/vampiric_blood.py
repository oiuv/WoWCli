"""Observe Vampiric Blood health fields and incoming healing."""

import math
import time

from wowcli.gameplay import auras


SPELL = 55233
GLYPH = 532


def glyph_active(play):
    layout = play.talent_layout
    if layout is None or layout.active_group is None:
        return None
    return GLYPH in layout.groups[layout.active_group].glyph_ids


def health(unit):
    return {"current": unit.health, "maximum": unit.max_health or None}


def _amount(aura, index):
    amounts = aura["effect_amounts"]
    if aura["effect_mask"] & (1 << index) and index < len(amounts) and math.isfinite(amounts[index]):
        return amounts[index]
    return None


def observe(world, unit, applied, before, deadline, wait, context_status):
    play, log = world.play, world.combat_log
    guid = str(unit.guid)
    aura = applied[2]
    maximum_bonus = _amount(aura, 1)
    heal_bonus = _amount(aura, 0)

    def aura_active():
        current = auras.observed_aura(play.combat.auras.get(unit.guid, {}), SPELL, unit.guid)
        return (current is not None and auras.observed_change(applied, current) is None
                and auras.reported_aura(current)["remaining_ms"] != 0)

    if maximum_bonus and before["maximum"] is not None:
        play._wait(lambda: context_status() or not aura_active() or unit.max_health != before["maximum"],
                   max(0.0, deadline - time.monotonic()), step=0.05)
    if status := context_status():
        return {"observation_end": status}
    active = health(unit) if aura_active() else None
    delta = None
    if active is not None and active["maximum"] is not None and before["maximum"] is not None:
        delta = active["maximum"] - before["maximum"]
    result = {"healing_received_pct": heal_bonus, "maximum_health_bonus": maximum_bonus,
              "health_before": before, "health_active": active, "observed_maximum_delta": delta}
    if not wait:
        return result

    heals = []
    since = int((applied[1] - log.started) * 1000)
    sequence = 0
    ended = False
    stop = time.monotonic() + wait

    def collect():
        nonlocal sequence, ended
        if context_status():
            return True
        if not aura_active():
            ended = True
            return True
        heals.extend(event for event in log.events if event["sequence"] > sequence and event["time_ms"] >= since
                     and event["type"] == "heal" and event["target_guid"] == guid)
        sequence = log.sequence
        return False

    play._wait(collect, wait, step=0.05)
    if ended and delta and not context_status():
        play._wait(lambda: context_status() or unit.max_health != active["maximum"],
                   min(0.5, max(0.0, stop - time.monotonic())), step=0.05)
    status = context_status() or ("aura_ended" if ended else "window_elapsed")
    return dict(result, observation_end=status, healing=heals,
                health_after=health(unit) if status == "aura_ended" else None)
