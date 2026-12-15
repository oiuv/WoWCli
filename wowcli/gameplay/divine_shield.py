"""Observe Divine Shield, its shared lockout, and incoming immunity events."""

import time

from wowcli.gameplay import auras


SPELL = 642
FORBEARANCE = 25771


def active_forbearance(play, guid):
    return next((aura for aura in play.combat.snapshot(guid)["auras"]
                 if aura["spell_id"] == FORBEARANCE and aura["remaining_ms"] != 0), None)


def harmful_auras(play, guid):
    return {(aura["spell_id"], aura["caster_guid"]): aura for aura in play.combat.snapshot(guid)["auras"]
            if aura["flags"] & 0x10 and aura["remaining_ms"] != 0}


def removed_auras(play, guid, before, started):
    current = harmful_auras(play, guid)
    elapsed_ms = (time.monotonic() - started) * 1000
    return [aura for key, aura in before.items()
            if key not in current and (aura["remaining_ms"] is None or aura["remaining_ms"] > elapsed_ms)]


def observe_immunity(world, unit, applied, checkpoint, wait, context_status):
    play, log = world.play, world.combat_log
    guid = str(unit.guid)
    applied_ms = int((applied[1] - log.started) * 1000)
    sequence = checkpoint
    immune = []
    end_reason = "window_elapsed"

    def collect():
        nonlocal sequence, end_reason
        status = context_status()
        if status:
            end_reason = status
            return True
        slots = play.combat.auras.get(unit.guid, {})
        current = auras.observed_aura(slots, SPELL, unit.guid)
        if (current is None or auras.observed_change(applied, current) is not None
                or auras.reported_aura(current)["remaining_ms"] == 0):
            end_reason = "aura_ended"
            return True
        for event in log.events:
            if (event["sequence"] > sequence and event["time_ms"] >= applied_ms and event["type"] == "miss"
                    and event["target_guid"] == guid and event["reason_name"] in ("IMMUNE", "IMMUNE2")):
                immune.append(event)
        sequence = log.sequence
        return False

    play._wait(collect, wait, step=0.05)
    return {"status": "observed" if immune else "unconfirmed", "end_reason": end_reason, "events": immune}
