"""Summarize recipient damage observed during an owned Hand of Purity aura."""

DIRECT_METHODS = {"spell", "melee", "damage_shield"}


def observe_damage(world, same_session, unit, aura_slot, aura_stamp, wait):
    play, log = world.play, world.combat_log
    guid = str(unit.guid)
    sequence = log.sequence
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
        if (aura is None or aura[0] != aura_stamp
                or not any(row["slot"] == aura_slot and row["remaining_ms"] != 0
                           for row in play.combat.snapshot(unit.guid)["auras"])):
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
