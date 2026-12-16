"""Use Unending Resolve and observe its active or glyphed protection."""

import math
import time

from wowcli.gameplay import auras
from wowcli.session import emit_data


SPELL = 104773
SHORT_GLYPH, SHORT_GLYPH_AURA = 759, 146964
ETERNAL_GLYPH, ETERNAL_GLYPH_AURA, PASSIVE_SPELL = 911, 148683, 149495
SHORT_COOLDOWN_REDUCTION_MS = 60_000
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: unending-resolve status | unending-resolve [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _active_glyphs(layout):
    return layout.groups[layout.active_group].glyph_ids if layout and layout.active_group is not None else ()


def cooldown_reduction_ms(slots, caster, layout):
    # The realm can apply the glyph's spell modifiers without exposing its aura.
    if SHORT_GLYPH in _active_glyphs(layout):
        return SHORT_COOLDOWN_REDUCTION_MS
    glyph = auras.observed_aura(slots, SHORT_GLYPH_AURA, caster)
    return SHORT_COOLDOWN_REDUCTION_MS if glyph is not None and auras.reported_aura(glyph)["remaining_ms"] != 0 else 0


def _active_profile(world):
    layout = world.play.talent_layout
    glyph_ids = _active_glyphs(layout)
    eternal = auras.active_self_aura(world, ETERNAL_GLYPH_AURA)
    passive = auras.active_self_aura(world, PASSIVE_SPELL)
    if eternal is not None or passive is not None or ETERNAL_GLYPH in glyph_ids:
        return "eternal_glyph", 10, (passive, 0) if passive is not None else (eternal, 1)
    active = auras.active_self_aura(world, SPELL)
    if SHORT_GLYPH in glyph_ids or auras.active_self_aura(world, SHORT_GLYPH_AURA) is not None:
        return "short_glyph", 20, (active, 2)
    if layout is None or layout.active_group is None:
        return "unknown", None, (active, 2)
    return "standard", 40, (active, 2)


def _protection(observed, damage_index):
    if observed is None:
        return {"aura": None, "observed_damage_reduction_pct": None,
                "interrupt_protection": False, "silence_protection": False, "pushback_protection": False}
    aura = auras.reported_aura(observed)
    mask, amounts = aura["effect_mask"], aura["effect_amounts"]
    reduction = -amounts[damage_index] if mask & (1 << damage_index) and damage_index < len(amounts) else None
    active = aura["spell_id"] == SPELL
    return {"aura": aura, "observed_damage_reduction_pct": reduction,
            "interrupt_protection": active and bool(mask & 1),
            "pushback_protection": active and bool(mask & (1 << 1)),
            "silence_protection": active and bool(mask & (1 << 3))}


def _watch(world, applied, checkpoint, wait, same_context):
    log, caster = world.combat_log, str(world.char_guid)
    first_ms = int((applied[1] - log.started) * 1000)
    damage, immune = [], []
    end = "window_elapsed"

    def collect():
        nonlocal checkpoint, end
        if not same_context():
            end = "session_changed"
            return True
        active = auras.active_self_aura(world, SPELL)
        if active is None or auras.observed_change(applied, active) is not None:
            end = "aura_ended"
            return True
        for row in log.events:
            if row["sequence"] <= checkpoint or row["time_ms"] < first_ms or row["target_guid"] != caster:
                continue
            if row["type"] == "damage" and row["amount"]:
                damage.append(row)
            elif row["type"] == "miss" and row["reason_name"] in {"IMMUNE", "IMMUNE2"}:
                immune.append(row)
        checkpoint = log.sequence
        return False

    world.play._wait(collect, wait, step=0.05)
    return {"damage_taken": damage, "immune_misses": immune, "end_reason": end}


def _run(world, status_only, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if me is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")

    mode, expected_reduction, (active, index) = _active_profile(world)
    result.update(mode=mode, expected_damage_reduction_pct=expected_reduction, **_protection(active, index))
    if mode == "eternal_glyph":
        passive_confirmed = active is not None and bool(active[2]["effect_mask"] & (1 << index))
        return dict(result, status="passive" if passive_confirmed else "passive_unconfirmed")

    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=status_only or preview)
    if status_only:
        return dict(result, status="active" if active else "inactive", cooldown=cooldown)
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    if active is not None:
        return dict(result, status="already_active")
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    started, checkpoint = time.monotonic(), world.combat_log.sequence
    cast = world.casts.run(world, SPELL, caster, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def applied():
        nonlocal active
        if not same_context():
            return True
        active = auras.active_self_aura(world, SPELL)
        return active is not None and active[1] >= started

    play._wait(applied, max(0.0, started + timeout - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    if active is None or active[1] < started:
        return dict(result, status="aura_unconfirmed")
    result.update(_protection(active, 2))
    if wait:
        result["incoming"] = _watch(world, active, checkpoint, wait, same_context)
        if not same_context():
            return dict(result, status="session_changed")
    return dict(result, status="applied")


def execute(world, args, positional, options):
    if (positional not in ([], ["status"]) or (positional and options) or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"
            or ("preview" in options and "wait" in options)):
        raise ValueError(USAGE)
    timeout, wait = float(options.get("timeout", DEFAULT_TIMEOUT)), float(options.get("wait", 0))
    if not all(map(math.isfinite, (timeout, wait))) or timeout <= 0 or wait < 0:
        raise ValueError("unending-resolve requires a positive timeout and a nonnegative wait")
    result = _run(world, bool(positional), "preview" in options, timeout, wait)
    emit_data(world, "unending_resolve", result)
