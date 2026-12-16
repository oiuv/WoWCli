"""Toggle Burning Rush and track its health and movement updates."""

import math
import time

from wowcli.gameplay import aura_cancel, auras
from wowcli.session import emit_data


SPELL = 111400
HEALTH_TICK_PCT = 4
AUTO_STOP_HEALTH_PCT = 4
BASE_SPEED_BONUS_PCT, BASE_SLOW_FLOOR_PCT = 50, 100
DEFAULT_TIMEOUT = 5.0
USAGE = ("usage: burning-rush on [preview=1] [timeout=SECONDS] [wait=SECONDS] | "
         "burning-rush off [preview=1] [timeout=SECONDS] | burning-rush status [wait=SECONDS]")


def _state(world, player):
    play = world.play
    observed = auras.active_self_aura(world, SPELL)
    aura = auras.reported_aura(observed) if observed is not None else None
    speed = round(play.run_speed(), 4)
    if aura is not None:
        mask, values = aura["effect_mask"], aura["effect_amounts"]
        speed_bonus = values[0] if mask & 1 and values else None
        slow_floor = values[2] if mask & 4 and len(values) > 2 else None
    else:
        speed_bonus = slow_floor = None
    return {"aura": aura, "health": player.health, "max_health": player.max_health,
            "health_percent": round(100 * player.health / player.max_health, 3) if player.max_health else None,
            "run_speed_yards_per_second": speed, "speed_bonus_percent": speed_bonus,
            "minimum_run_speed_percent": slow_floor}


def _observe(world, player, wait, same_context):
    started = time.monotonic()
    previous = player.health
    changes = []
    end = "window_elapsed"

    def collect():
        nonlocal previous, end
        if not same_context():
            end = "session_changed"
            return True
        health = player.health
        if health != previous:
            changes.append({"elapsed_ms": round((time.monotonic() - started) * 1000),
                            "before": previous, "after": health, "delta": health - previous})
            previous = health
        if auras.active_self_aura(world, SPELL) is not None:
            return False
        if player.max_health and 0 < health * 100 <= player.max_health * AUTO_STOP_HEALTH_PCT:
            end = "ended_at_low_health"
        else:
            end = "aura_ended"
        return True

    world.play._wait(collect, wait, step=0.05)
    return {"end_reason": end, "health_changes": changes}


def _run(world, action, preview, timeout, wait, writer):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"action": action, "spell_id": SPELL, "preview": preview, "request_sent": False,
              "health_cost_percent_per_second": HEALTH_TICK_PCT, "auto_stop_health_percent": AUTO_STOP_HEALTH_PCT,
              "base_speed_bonus_percent": BASE_SPEED_BONUS_PCT, "base_slow_floor_percent": BASE_SLOW_FLOOR_PCT}
    if player is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    before = _state(world, player)
    result["before"] = before
    active = before["aura"] is not None

    def finish(status):
        if not same_context():
            return dict(result, status="session_changed")
        return dict(result, status=status, after=_state(world, player))

    if action == "status":
        if active and wait:
            result["observation"] = _observe(world, player, wait, same_context)
        if not same_context():
            return dict(result, status="session_changed")
        return finish("active" if auras.active_self_aura(world, SPELL) is not None else "inactive")

    if action == "off":
        if not active:
            return finish("already_inactive")
        if preview:
            return finish("ready")

        def send(spell):
            world.send_packet(aura_cancel.CANCEL_AURA, aura_cancel.encode_request(writer, caster, spell))

        canceled = aura_cancel.cancel(world, caster, str(SPELL), send, same_context, timeout=timeout)
        result.update(cancellation=canceled, request_sent=canceled["request_sent"])
        return finish("stopped" if canceled["status"] == "removed" else canceled["status"])

    if active:
        return finish("already_active")
    if SPELL not in play.known_spells:
        return finish("spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return finish("unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return finish("ready")

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return finish(cast["status"])

    play._wait(lambda: not same_context() or auras.active_self_aura(world, SPELL) is not None,
               max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    if auras.active_self_aura(world, SPELL) is None:
        return finish("activation_unconfirmed")
    result["activated"] = _state(world, player)
    if wait:
        result["observation"] = _observe(world, player, wait, same_context)
    return finish("started")


def execute(world, args, positional, options, writer):
    if len(positional) != 1 or len(args) != len(positional) + len(options):
        raise ValueError(USAGE)
    action = positional[0]
    allowed = {"on": {"preview", "wait", "timeout"}, "off": {"preview", "timeout"}, "status": {"wait"}}.get(action)
    if (allowed is None or options.keys() - allowed or options.get("preview", "1") != "1"
            or ("preview" in options and "wait" in options)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if not all(map(math.isfinite, (timeout, wait))) or timeout <= 0 or wait < 0:
        raise ValueError("burning-rush requires a positive timeout and a nonnegative wait")
    result = _run(world, action, "preview" in options, timeout, wait, writer)
    emit_data(world, "burning_rush", result)
