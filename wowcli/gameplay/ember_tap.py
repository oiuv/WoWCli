"""Spend a Burning Ember on a confirmed Ember Tap self-heal."""

import math
import time

from wowcli.gameplay import auras, combat_log
from wowcli.session import emit_data


SPELL, GLYPH_AURA, GLYPH_ID = 114635, 63304, 757
BURNING_EMBERS, EMBER_SLOT, EMBER_COST = 14, 3, 10
HEAL_OVER_TIME_EFFECT = 1 << 2
DEFAULT_TIMEOUT = 13.0
USAGE = "usage: ember-tap [preview=1] [timeout=SECONDS]"


def _resources(unit, fields):
    power, maximum = fields
    return {"health": unit.health, "max_health": unit.max_health,
            "ember_units": unit.fields.get(power + EMBER_SLOT),
            "max_ember_units": unit.fields.get(maximum + EMBER_SLOT)}


def _glyph(world):
    if auras.active_self_aura(world, GLYPH_AURA) is not None:
        return True
    layout = world.play.talent_layout
    if layout is not None and layout.active_group is not None:
        return GLYPH_ID in layout.groups[layout.active_group].glyph_ids
    return None


def _periodic_aura(world):
    caster = world.char_guid
    effect = auras.observed_aura(world.play.combat.auras.get(caster, {}), SPELL, caster)
    if effect is not None and effect[2]["effect_mask"] & HEAL_OVER_TIME_EFFECT:
        return effect
    return None


def _watch(world, previous, checkpoint, deadline, same_context):
    play, log, caster = world.play, world.combat_log, str(world.char_guid)
    applied = aura = settled_at = None
    heals = []
    end = "timed_out"

    def sample():
        nonlocal applied, aura, heals, end, settled_at
        if not same_context():
            return True
        current = _periodic_aura(world)
        if applied is None and auras.observed_change(previous, current):
            applied, aura = current, auras.reported_aura(current)

        # A tick from an earlier Ember Tap may arrive before its replacement.
        first_tick_ms = int((applied[1] - log.started) * 1000) if applied is not None else None
        heals = [row for row in log.events if row["sequence"] > checkpoint
                 and row["type"] == "heal" and row["spell_id"] == SPELL
                 and row["source_guid"] == row["target_guid"] == caster
                 and (row["method"] == "spell" or (row["method"] == "periodic"
                      and first_tick_ms is not None and row["time_ms"] >= first_tick_ms))]

        if applied is not None and current is None:
            end = "aura_ended"
        elif applied is None and any(row["method"] == "spell" for row in heals):
            end = "instant_heal"
        elif play.is_dead():
            end = "caster_died"
        else:
            end, settled_at = "timed_out", None
            return False

        # The final heal and the target's health field can arrive separately.
        now = time.monotonic()
        settled_at = now if settled_at is None else settled_at
        return now - settled_at >= 0.25

    play._wait(sample, max(0.0, deadline - time.monotonic()), step=0.05)
    if same_context():
        sample()
    return heals, aura, end


def _run(world, fields, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if (me is None or map_id is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    before = _resources(me, fields)
    glyph = _glyph(world)
    mode = ("over_time" if glyph else "instant") if glyph is not None else None
    result.update(before=before, glyph_of_ember_tap=glyph, expected_heal_mode=mode,
                  expected_ember_cost=EMBER_COST)
    if before["ember_units"] is not None and before["ember_units"] < EMBER_COST:
        return dict(result, status="insufficient_embers")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    previous = _periodic_aura(world)
    checkpoint = world.combat_log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(caster) not in cast["hits"]:
        return dict(result, status="self_not_hit")

    heals, aura, end = _watch(world, previous, checkpoint, deadline, same_context)
    if not same_context():
        return dict(result, status="session_changed")
    after = _resources(me, fields)
    released_power = cast.get("power_after")
    after_cost = (released_power["current"]
                  if released_power is not None and released_power["type"] == BURNING_EMBERS else None)
    spent = (before["ember_units"] - after_cost
             if before["ember_units"] is not None and after_cost is not None else None)
    totals = combat_log.healing_totals(heals)
    status = "healed" if totals["effective_amount"] else "no_effective_healing" if heals else "heal_unconfirmed"
    return dict(result, status=status, observation_end=end, after=after, ember_units_after_cost=after_cost,
                ember_units_spent=spent, aura=aura, heals=heals, healing=totals)


def execute(world, args, positional, options, fields):
    if (positional or len(args) != len(options) or set(options) - {"preview", "timeout"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("ember-tap timeout must be finite and positive")
    emit_data(world, "ember_tap", _run(world, fields, "preview" in options, timeout))
