"""Convert a warlock's health or future healing into mana."""

import math
import time

from wowcli.gameplay import auras
from wowcli.session import emit_data


SPELL, GLYPH_AURA, GLYPH_ID = 1454, 63320, 760
CHAOTIC_ENERGY = 111546
MANA, COMPONENT_PCT = 0, 15
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: life-tap [preview=1] [timeout=SECONDS]"


def _vitals(unit, fields):
    return {"health": unit.health, "max_health": unit.max_health,
            "mana": unit.fields.get(fields[0]), "max_mana": unit.fields.get(fields[1])}


def _glyph(world):
    if auras.active_self_aura(world, GLYPH_AURA) is not None:
        return True
    layout = world.play.talent_layout
    return GLYPH_ID in layout.groups[layout.active_group].glyph_ids if layout and layout.active_group is not None else None


def _absorb(effect):
    if effect is None:
        return None
    aura = auras.reported_aura(effect)
    amounts = aura["effect_amounts"]
    remaining = amounts[2] if aura["effect_mask"] & 4 and len(amounts) > 2 else None
    return {"aura": aura, "remaining_healing_absorb": remaining}


def _delta(before, after, key):
    return after[key] - before[key] if before[key] is not None and after[key] is not None else None


def _run(world, fields, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if (me is None or map_id is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if CHAOTIC_ENERGY in play.known_spells:
        return dict(result, status="passive_replacement", replacement_spell_id=CHAOTIC_ENERGY)
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    glyph = _glyph(world)
    before = _vitals(me, fields)
    previous = auras.active_self_aura(world, SPELL)
    absorb_before = _absorb(previous)
    max_health = before["max_health"]
    amount = max_health * COMPONENT_PCT // 100 if max_health else None
    expected_health = (0 if glyph else amount) if glyph is not None else None
    result.update(glyph_active=glyph, before=before, expected_mana_energize=amount,
                  expected_health_cost=expected_health, expected_added_healing_absorb=amount if glyph else None,
                  healing_absorb_before=absorb_before)
    if max_health and before["health"] * 100 <= max_health * COMPONENT_PCT:
        return dict(result, status="health_too_low")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    log = world.combat_log
    checkpoint = log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(caster) not in cast["hits"]:
        return dict(result, status="self_not_hit")

    energize = None
    received_at = None
    changed_absorb = None

    def received():
        nonlocal energize, received_at, changed_absorb
        if not same_context():
            return True
        if energize is None:
            energize = next((row for row in log.events if row["sequence"] > checkpoint and row["type"] == "energize"
                             and row["spell_id"] == SPELL and row["power_type"] == MANA
                             and row["source_guid"] == row["target_guid"] == str(caster)), None)
        current = auras.active_self_aura(world, SPELL)
        observed = _absorb(current)
        if current is not None and (auras.observed_change(previous, current) is not None
                                    or (absorb_before and observed["remaining_healing_absorb"]
                                        != absorb_before["remaining_healing_absorb"])):
            changed_absorb = observed
        if energize is None:
            return False
        # The power and health fields or glyph aura can follow the energize packet.
        now = time.monotonic()
        received_at = now if received_at is None else received_at
        return now - received_at >= 0.25

    play._wait(received, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    after = _vitals(me, fields)
    mana_delta = _delta(before, after, "mana")
    health_delta = _delta(before, after, "health")
    if energize is None:
        status = "energize_unconfirmed"
    elif mana_delta == 0:
        status = "no_mana_gained"
    else:
        status = "converted"
    return dict(result, status=status, after=after, mana_delta=mana_delta, health_delta=health_delta,
                energize=energize, healing_absorb_after=changed_absorb)


def execute(world, args, positional, options, fields):
    preview = "preview" in options
    if (positional or len(args) != len(options) or options.keys() - {"preview", "timeout"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(USAGE)
    emit_data(world, "life_tap", _run(world, fields, preview, timeout))
