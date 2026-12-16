"""Summarize incoming damage while a confirmed aura is active."""

import time

from wowcli.gameplay import auras


DIRECT_METHODS = {"spell", "melee", "damage_shield"}


def observe_damage(world, same_session, unit, aura_slot, aura_stamp, wait):
    play, log = world.play, world.combat_log
    guid = str(unit.guid)
    sequence = log.sequence
    initial = play.combat.auras.get(unit.guid, {}).get(aura_slot)
    direct, periodic = [], []
    end_reason = "window_elapsed"

    def collect():
        nonlocal sequence, end_reason
        if not same_session():
            end_reason = "session_changed"
            return True
        if play.objs.get(unit.guid) is not unit:
            end_reason = "target_left_view"
            return True
        aura = play.combat.auras.get(unit.guid, {}).get(aura_slot)
        if (initial is None or initial[0] != aura_stamp or aura is None
                or aura[1]["spell_id"] != initial[1]["spell_id"]
                or aura[1]["caster_guid"] != initial[1]["caster_guid"]
                or auras.observed_change((aura_slot, *initial), (aura_slot, *aura)) is not None
                or auras.reported_aura((aura_slot, *aura))["remaining_ms"] == 0):
            end_reason = "aura_ended"
            return True
        for event in log.events:
            if event["sequence"] <= sequence or event["type"] != "damage" or event["target_guid"] != guid:
                continue
            if event["method"] == "periodic":
                periodic.append(event)
            elif event["method"] in DIRECT_METHODS:
                direct.append(event)
        sequence = log.sequence
        return False

    play._wait(collect, wait, step=0.05)
    return {"status": "observed" if direct or periodic else "no_damage_observed",
            "end_reason": end_reason, "direct": direct, "periodic": periodic,
            "periodic_absorbed": sum(event["absorbed"] for event in periodic)}


def harmful_auras(play, guid):
    return {(aura["spell_id"], aura["caster_guid"]): aura for aura in play.combat.snapshot(guid)["auras"]
            if aura["flags"] & 0x10 and aura["remaining_ms"] != 0}


def removed_auras(play, guid, before, started):
    current = harmful_auras(play, guid)
    elapsed_ms = (time.monotonic() - started) * 1000
    return [aura for key, aura in before.items()
            if key not in current and (aura["remaining_ms"] is None or aura["remaining_ms"] > elapsed_ms)]


def observe_immunity(world, unit, applied, checkpoint, wait, context_status):
    return observe_spell_misses(world, unit, applied, checkpoint, wait, context_status, ("IMMUNE", "IMMUNE2"))


def observe_spell_misses(world, unit, applied, checkpoint, wait, context_status, reasons, *, first_stamp=None):
    """Collect reported spell outcomes while this exact aura remains active."""
    play, log = world.play, world.combat_log
    guid = str(unit.guid)
    applied_ms = int(((applied[1] if first_stamp is None else first_stamp) - log.started) * 1000)
    sequence = checkpoint
    misses = []
    end_reason = "window_elapsed"

    def collect():
        nonlocal sequence, end_reason
        status = context_status()
        if status:
            end_reason = status
            return True
        slots = play.combat.auras.get(unit.guid, {})
        current = auras.observed_aura(slots, applied[2]["spell_id"], applied[2]["caster_guid"])
        if (current is None or auras.observed_change(applied, current) is not None
                or auras.reported_aura(current)["remaining_ms"] == 0):
            end_reason = "aura_ended"
            return True
        for event in log.events:
            if (event["sequence"] > sequence and event["time_ms"] >= applied_ms and event["type"] == "miss"
                    and event["target_guid"] == guid and event["reason_name"] in reasons):
                misses.append(event)
        sequence = log.sequence
        return False

    play._wait(collect, wait, step=0.05)
    return {"status": "observed" if misses else "unconfirmed", "end_reason": end_reason, "events": misses}
