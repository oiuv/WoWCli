"""Summarize incoming damage while a confirmed aura is active."""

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
