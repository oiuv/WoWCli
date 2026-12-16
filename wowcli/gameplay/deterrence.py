"""Activate Hunter Deterrence and observe combat while it is active."""

import math
import time

from wowcli.gameplay import auras
from wowcli.session import emit_data


SPELLS = (148467, 19263)
GLYPH_ID = 357
GLYPH_AURA = 56850
DEFAULT_TIMEOUT = 4.0
USAGE = "usage: deterrence [preview=1] [timeout=SECONDS] [wait=SECONDS] | deterrence status"


def _active(world):
    for spell in SPELLS:
        aura = auras.active_self_aura(world, spell)
        if aura is not None:
            return aura
    return None


def _aura_report(active):
    if active is None:
        return {"aura": None, "observed_damage_reduction_pct": None}
    aura = auras.reported_aura(active)
    amounts = aura["effect_amounts"]
    reduction = -amounts[4] if len(amounts) > 4 and aura["effect_mask"] & (1 << 4) else None
    return {"aura": aura, "observed_damage_reduction_pct": reduction}


def _glyph(world):
    layout = world.play.talent_layout
    if auras.active_self_aura(world, GLYPH_AURA) is not None:
        return True
    if layout is not None and layout.active_group is not None:
        return GLYPH_ID in layout.groups[layout.active_group].glyph_ids
    return None


def _charges(world, spell):
    data = world.spell_charges.snapshot(spell=spell)["charges"]
    return data[0] if data else None


def _watch(world, aura, checkpoint, wait, same_session):
    log = world.combat_log
    guid = str(world.char_guid)
    first_ms = int((aura[1] - log.started) * 1000)
    attacks = {"spells_deflected": [], "melee_avoided": [], "damage_taken": []}
    end_reason = "window_elapsed"

    def collect():
        nonlocal checkpoint, end_reason
        if not same_session():
            end_reason = "session_changed"
            return True
        active = _active(world)
        if active is None or auras.observed_change(aura, active) is not None:
            end_reason = "aura_ended"
            return True
        for event in log.events:
            if event["sequence"] <= checkpoint or event["time_ms"] < first_ms or event["target_guid"] != guid:
                continue
            if event["type"] == "miss" and event["reason_name"] == "DEFLECT":
                attacks["spells_deflected"].append(event)
            elif event["type"] == "damage":
                if event["amount"] > 0 or event.get("absorbed", 0) > 0:
                    attacks["damage_taken"].append(event)
                elif event["method"] == "melee" and event.get("melee_outcome") in ("MISS", "DODGE", "PARRY", "DEFLECT"):
                    attacks["melee_avoided"].append(event)
        checkpoint = log.sequence
        return False

    world.play._wait(collect, wait, step=0.05)
    return dict(attacks, end_reason=end_reason)


def _run(world, status_only, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    spell = next((spell for spell in SPELLS if spell in play.known_spells), None)
    result = {"spell_id": spell, "preview": preview, "request_sent": False}

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    if me is None or map_id is None or not same_session():
        return dict(result, status="unavailable")
    if spell is None:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    glyph = _glyph(world)
    active = _active(world)
    charges = _charges(world, spell)
    result.update(glyph_active=glyph, expected_damage_reduction_pct=30 + 20 * glyph if glyph is not None else None,
                  charges=charges, **_aura_report(active))
    if status_only:
        return dict(result, status="active" if active is not None else "inactive")
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    if active is not None:
        return dict(result, status="already_active")
    if charges is not None and charges["available"] == 0:
        return dict(result, status="charges_depleted")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                            include_spell_estimates=preview)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready" if charges and charges["available"] is not None else "charges_unconfirmed")

    checkpoint = world.combat_log.sequence
    started = time.monotonic()
    cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def applied():
        nonlocal active
        if not same_session():
            return True
        active = _active(world)
        return active is not None and active[1] >= started

    if not applied():
        play._wait(applied, max(0.0, started + timeout - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    result["charges_after"] = _charges(world, spell)
    if active is None or active[1] < started:
        return dict(result, status="aura_unconfirmed")
    result.update(_aura_report(active))
    if wait:
        result["incoming"] = _watch(world, active, checkpoint, wait, same_session)
        if not same_session():
            return dict(result, status="session_changed")
    return dict(result, status="applied")


def execute(world, args, positional, options):
    if (positional not in ([], ["status"]) or (positional and options)
            or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"
            or ("preview" in options and "wait" in options)):
        raise ValueError(USAGE)
    timeout, wait = float(options.get("timeout", DEFAULT_TIMEOUT)), float(options.get("wait", 0))
    if not all(math.isfinite(v) for v in (timeout, wait)) or timeout <= 0 or wait < 0:
        raise ValueError(USAGE)
    emit_data(world, "deterrence", _run(world, bool(positional), "preview" in options, timeout, wait))
