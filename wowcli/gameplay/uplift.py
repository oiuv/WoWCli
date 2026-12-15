"""Heal the monk's active Renewing Mist carriers with Uplift."""

import math
import time

from wowcli.gameplay import auras, combat_log
from wowcli.session import emit_data


SPELL = 116670
RENEWING_MIST = 119611
UPLIFT_AVAILABLE = 123757
THUNDER_FOCUS_TEA = 116680
WISE_SERPENT = 115070
CHI, DEFAULT_COST = 12, 2
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: uplift [preview=1] [timeout=SECONDS]"


def _heals(log, checkpoint, source, targets):
    return [row for row in log.events if row["sequence"] > checkpoint and row["type"] == "heal"
            and row["spell_id"] == SPELL and row["source_guid"] == source and row["target_guid"] in targets]


def _refreshes(tracker, checkpoint, targets):
    return {row["target_guid"] for row in tracker.events if row["sequence"] > checkpoint
            and row["type"] == "aura" and row["action"] == "refreshed" and row["spell_id"] == RENEWING_MIST
            and row["target_guid"] in targets}


def _run(world, preview, timeout, first_power, unit_start):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if (player is None or map_id is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if not auras.active_self_aura(world, WISE_SERPENT):
        return dict(result, status="stance_required", required_aura_id=WISE_SERPENT)

    tracker = play.charged_healing["renewing-mist"]
    before = tracker.carriers(world)
    tea_before = auras.active_self_aura(world, THUNDER_FOCUS_TEA) is not None
    result.update(carriers_before=before, thunder_focus_tea_before=tea_before)
    if (not before and caster in play.combat.complete_auras
            and not auras.active_self_aura(world, UPLIFT_AVAILABLE)):
        return dict(result, status="no_active_mist")

    cost = play.combat.spell_costs.estimate(world, SPELL, unit_start)
    chi_cost = cost.get("cost", DEFAULT_COST) if cost.get("power_type") == CHI else DEFAULT_COST
    chi_before = player.u32(first_power + 4)
    result.update(chi_before=chi_before, chi_cost=chi_cost)
    if chi_before < chi_cost:
        return dict(result, status="insufficient_chi")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    log = world.combat_log
    combat_checkpoint, mist_checkpoint = log.sequence, tracker.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    hits = set(cast["hits"])
    visible_hits = hits.intersection(row["target_guid"] for row in before)
    heals, refreshed = [], set()
    tea_after = tea_before

    def collect():
        nonlocal heals, refreshed, tea_after
        if not same_session():
            return True
        heals = _heals(log, combat_checkpoint, str(caster), hits)
        refreshed = _refreshes(tracker, mist_checkpoint, hits)
        tea_after = auras.active_self_aura(world, THUNDER_FOCUS_TEA) is not None
        return hits.issubset(row["target_guid"] for row in heals) and (
            not tea_before or (not tea_after and visible_hits <= refreshed))

    play._wait(collect, max(0., deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    power = cast.get("power_after") or {}
    chi_after = power["current"] if power.get("type") == CHI else player.u32(first_power + 4)
    missing = hits.difference(row["target_guid"] for row in heals)
    if not hits:
        status = "no_targets"
    elif not missing:
        status = "healing_observed"
    else:
        status = "heals_partial" if heals else "heal_unconfirmed"
    return dict(result, status=status, chi_after=chi_after, thunder_focus_tea_after=tea_after,
                refreshed_guids=sorted(refreshed), carriers_after=tracker.carriers(world),
                unconfirmed_hit_guids=sorted(missing), heals=heals, healing=combat_log.healing_totals(heals))


def execute(world, args, positional, options, first_power, unit_start):
    if (positional or len(args) != len(options) or options.keys() - {"preview", "timeout"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("uplift requires a finite positive timeout")
    emit_data(world, "uplift", _run(world, "preview" in options, timeout, first_power, unit_start))
