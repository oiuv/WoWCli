"""Apply Sacrificial Pact and show which unit pays its health cost."""

import math
import time

from wowcli.gameplay import auras, damage_shields
from wowcli.session import emit_data


SPELL = 108416
HEALTH_COST_PERCENT = 25
SHIELD_PERCENT_OF_COST = 400
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: sacrificial-pact status | sacrificial-pact [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _payer(play, player, caster, summon_field):
    guid = player.u64(summon_field)
    if not guid:
        return player, {"kind": "warlock", "guid": str(caster), "health": player.health,
                        "max_health": player.max_health}
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "unit" or not unit.max_health:
        return None, {"kind": "demon", "guid": str(guid), "health": None, "max_health": None}
    return unit, {"kind": "demon", "guid": str(guid), "entry": unit.entry, "health": unit.health,
                  "max_health": unit.max_health}


def _shield(effect):
    if effect is None:
        return None
    aura = auras.reported_aura(effect)
    return dict(aura, remaining_absorb=damage_shields.remaining_absorb(aura, 0))


def _run(world, status_only, preview, timeout, wait, summon_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False,
              "current_health_cost_percent": HEALTH_COST_PERCENT, "shield_percent_of_cost": SHIELD_PERCENT_OF_COST}
    if me is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=status_only or preview)
    active = auras.active_self_aura(world, SPELL)
    if status_only:
        return dict(result, status="active" if active is not None else "inactive", shield=_shield(active), cooldown=cooldown)

    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    payer, before = _payer(play, me, caster, summon_field)
    health_before = me.health
    expected = before["health"] * HEALTH_COST_PERCENT // 100 if before["health"] is not None else None
    result.update(payer=before, expected_health_cost=expected, player_health_before=health_before,
                  expected_shield=expected * SHIELD_PERCENT_OF_COST // 100 if expected is not None else None)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    started, checkpoint = time.monotonic(), world.combat_log.sequence
    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    active, observed_at = None, None

    def observed():
        nonlocal active, observed_at
        if not same_context():
            return True
        current = auras.active_self_aura(world, SPELL)
        if current is None or current[1] < started:
            return False
        active = current
        now = time.monotonic()
        observed_at = now if observed_at is None else observed_at
        # The donor's health update can trail the shield aura.
        return (payer is not None and payer.health != before["health"]) or now - observed_at >= 0.25

    play._wait(observed, max(0.0, started + timeout - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    if active is None:
        return dict(result, status="shield_unconfirmed")

    payer_after, after = _payer(play, me, caster, summon_field)
    same_payer = payer is not None and payer is payer_after
    result.update(shield=_shield(active), player_health_after=me.health,
                  payer_health_after=after["health"] if same_payer else None,
                  payer_health_change=after["health"] - before["health"] if same_payer else None)
    if wait:
        result["observation"] = damage_shields.observe_school_absorb(world, me, active, checkpoint, wait, same_context)
        if not same_context():
            return dict(result, status="session_changed")
    return dict(result, status="applied")


def execute(world, args, positional, options, summon_field):
    if (positional not in ([], ["status"]) or (positional and options) or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"
            or ("preview" in options and "wait" in options)):
        raise ValueError(USAGE)
    timeout, wait = float(options.get("timeout", DEFAULT_TIMEOUT)), float(options.get("wait", 0))
    if not all(map(math.isfinite, (timeout, wait))) or timeout <= 0 or wait < 0:
        raise ValueError("sacrificial-pact requires a positive timeout and a nonnegative wait")
    result = _run(world, bool(positional), "preview" in options, timeout, wait, summon_field)
    emit_data(world, "sacrificial_pact", result)
