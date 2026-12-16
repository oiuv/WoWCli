"""Read Dampen Harm aura charges and incoming damage during its protection."""

from wowcli.gameplay import auras


SPELL = 122278
USAGE = "usage: dampen-harm [preview=1] [timeout=SECONDS] [wait=SECONDS] | dampen-harm status"
THRESHOLD_PCT = 20


def preview(unit):
    maximum = unit.max_health
    return {"base_duration_ms": 45000, "base_charges": 3, "expected_reduction_pct": 50,
            "threshold_pct_of_max_health": THRESHOLD_PCT,
            "threshold_damage": maximum * THRESHOLD_PCT // 100 if maximum else None}


def status(world):
    play, guid = world.play, world.char_guid
    result = {"spell_id": SPELL, "request_sent": False, "aura": None, "charges": None}
    unit = play.me()
    if unit is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    result.update(preview(unit))
    active = auras.active_self_aura(world, SPELL)
    if active is not None:
        aura = auras.reported_aura(active)
        return dict(result, status="active", aura=aura, charges=aura["stacks_or_charges"])
    if play.combat.snapshot(guid)["aura_baseline_received"]:
        return dict(result, status="inactive", charges=0)
    return dict(result, status="aura_unconfirmed")


def observe(world, applied, checkpoint, wait, context_status):
    log, guid = world.combat_log, str(world.char_guid)
    remaining = applied[2]["stacks_or_charges"]
    damage, changes = [], []
    end = "window_elapsed"

    def sample():
        nonlocal checkpoint, remaining, end
        if reason := context_status():
            end, remaining = reason, None
            return True

        # Combat events and aura updates can arrive in either order.
        for event in log.events:
            if event["sequence"] > checkpoint and event["type"] == "damage" and event["target_guid"] == guid:
                damage.append(event)
        checkpoint = log.sequence

        current = auras.active_self_aura(world, SPELL)
        if current is None:
            end, remaining = "aura_ended", 0
            return True
        if auras.observed_change(applied, current) is not None:
            end, remaining = "aura_replaced", None
            return True
        charges = current[2]["stacks_or_charges"]
        if charges != remaining:
            changes.append({"before": remaining, "after": charges})
            remaining = charges
        return False

    world.play._wait(sample, wait, step=0.05)
    return {"end_reason": end, "charges_remaining": remaining, "charge_changes": changes, "incoming_damage": damage}
