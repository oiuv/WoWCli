"""Activate the Warlock's specialization-specific Dark Soul buff."""

import math
import time

from wowcli.gameplay import auras, specializations
from wowcli.session import emit_data


VARIANTS = {
    265: (113860, "spell_haste"),
    266: (113861, "demonology_mastery"),
    267: (113858, "critical_strike"),
}
SPELL_IDS = frozenset(variant[0] for variant in VARIANTS.values())
ARCHIMONDES_DARKNESS = 108505
COOLDOWN_REDUCTION_MS = 100_000
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: dark-soul [preview=1] [timeout=SECONDS]"


def archimondes_darkness(slots, caster):
    active = auras.observed_aura(slots, ARCHIMONDES_DARKNESS, caster)
    return active is not None and auras.reported_aura(active)["remaining_ms"] != 0


def _charges(world, spell):
    snapshot = world.spell_charges.snapshot(spell=spell)
    if not snapshot["charges"]:
        return {"maximum": 2, "available": None, "source": "unknown",
                "next_charge_remaining_ms": None}
    row = snapshot["charges"][0]
    consumed = row["consumed"]
    return {"category_id": row["category_id"], "maximum": 2,
            "available": max(0, 2 - consumed) if consumed is not None else None,
            "next_charge_remaining_ms": row["next_charge_remaining_ms"], "source": row["source"]}


def _run(world, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"request_sent": False, "preview": preview}
    if (me is None or map_id is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if play.char_class != 9:
        return dict(result, status="wrong_class")
    spec = specializations.active_specialization(play.talent_layout)
    if spec not in VARIANTS:
        return dict(result, status="specialization_unavailable")
    spell, effect = VARIANTS[spec]
    result.update(spell_id=spell, specialization_id=spec, effect=effect)
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    talented = archimondes_darkness(play.combat.auras.get(caster, {}), caster)
    buffs = auras.active_self_aura(world, spell)
    charges = _charges(world, spell) if talented else None
    result.update(archimondes_darkness=talented, charges_before=charges,
                  aura_before=auras.reported_aura(buffs) if buffs is not None else None)
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    if charges is not None and charges["available"] == 0:
        return dict(result, status="no_charges")
    cooldown = play.combat.blocking_cooldown(
        caster, spell_id=spell, catalog=world.client_catalog, include_spell_estimates=True)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, caster, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(caster) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    applied = None

    def observed():
        nonlocal applied
        if not same_context():
            return True
        current = auras.active_self_aura(world, spell)
        if auras.observed_change(buffs, current) is not None:
            applied = current
        return applied is not None

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    return dict(
        result,
        status="applied" if applied is not None else "aura_unconfirmed",
        aura=auras.reported_aura(applied) if applied is not None else None,
        charges_after=_charges(world, spell) if talented else None,
        cooldown=play.combat.blocking_cooldown(
            caster, spell_id=spell, catalog=world.client_catalog, include_spell_estimates=True),
    )


def execute(world, args, positional, options):
    if (positional or len(args) != len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("dark-soul timeout must be finite and positive")
    emit_data(world, "dark_soul", _run(world, "preview" in options, timeout))
