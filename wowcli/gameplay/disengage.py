"""Check the hunter's backward jump before casting and report its outcome."""

import math
import time

from wowcli.gameplay import auras, flight_route, foot_path, jumping, knockback
from wowcli.session import emit_data


SPELL = 781
GLYPH_ID = 358
GLYPH_AURA = 56844
POSTHASTE = 109215
POSTHASTE_SPEED = 118922
NARROW_ESCAPE = 109298
WEB = 136634
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: disengage [preview=1] [timeout=SECONDS]"


def _launch(world, glyph):
    # DBC effect 0 leaps backward at 20 yd/s. EffectLeapBack integer-divides
    # the vertical effect by 10 after the glyph's 50 percent modifier.
    backward = world.orientation + math.pi
    return knockback.Launch(world.char_guid, 0, 20, -11 if glyph else -7,
                            math.sin(backward), math.cos(backward))


def _plan(terrain, map_id, origin, heading, launch):
    if terrain is None or not (data := terrain.default_data_dir()):
        return "navigation_unavailable", None
    try:
        collision = flight_route.model_data(terrain)
        if collision is None:
            return "collision_unavailable", None
        if not jumping._supported(data, collision, map_id, origin):
            return "ground_unknown", None
        target = knockback.landing(collision, map_id, origin, launch, data)
        if target is None:
            return "landing_unknown", None
        duration, destination = target
        if not jumping._walkable(terrain, map_id, destination):
            return "landing_unwalkable", None
        if jumping.trace_arc(collision, map_id, origin, destination, heading, duration,
                             lambda elapsed: launch.position(origin, elapsed)) is None:
            return "obstacle", None
        return "ready", target
    except terrain.NavError:
        return "navigation_unavailable", None
    except flight_route.COLLISION_ERRORS:
        return "collision_unavailable", None


def _matching(observation, sequence, launch):
    if observation is None or observation["sequence"] <= sequence:
        return False
    x, y = observation["direction"]
    return (math.isclose(observation["horizontal_speed"], launch.horizontal, abs_tol=0.01)
            and math.isclose(observation["vertical_speed"], launch.vertical, abs_tol=0.01)
            and math.hypot(x - launch.cosine, y - launch.sine) <= 0.05)


def _webs(play, caster, started):
    rows = []
    for guid, slots in play.combat.auras.items():
        unit = play.objs.get(guid)
        if unit is None or unit.kind != "unit":
            continue
        aura = auras.observed_aura(slots, WEB, caster)
        if aura is not None and aura[1] >= started:
            rows.append({"guid": str(guid), "entry": unit.entry, "aura": auras.reported_aura(aura)})
    return sorted(rows, key=lambda row: row["guid"])


def _run(world, terrain, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    movement = play.knockback
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    posthaste = POSTHASTE in play.known_spells
    if reason := foot_path.blocked(world, allow_root=posthaste):
        return dict(result, status=reason)
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    narrow = NARROW_ESCAPE in play.known_spells
    layout = play.talent_layout
    if layout is not None and layout.active_group is not None:
        glyph = GLYPH_ID in layout.groups[layout.active_group].glyph_ids
    else:
        glyph = auras.active_self_aura(world, GLYPH_AURA) is not None
    origin, facing = world.pos, world.orientation
    launch = _launch(world, glyph)
    result.update(map_id=map_id, origin=origin, facing=facing, glyph_of_disengage=glyph,
                  posthaste=posthaste, narrow_escape=narrow, rooted_before=play.rooted)
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                            include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    status, target = _plan(terrain, map_id, origin, facing + math.pi, launch)
    if target is None:
        return dict(result, status=status)
    duration, destination = target
    result.update(expected_landing=destination, expected_duration_ms=round(duration * 1000),
                  expected_distance_yards=round(math.dist(origin[:2], destination[:2]), 2))
    if preview:
        return dict(result, status="ready")

    sequence = movement.sequence
    started = time.monotonic()
    deadline = started + timeout

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    def report():
        observed = movement.last_movement
        return observed if _matching(observed, sequence, launch) else None

    def finished():
        if not same_session():
            return True
        return (observed := report()) is not None and observed["status"] != "started"

    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    play._wait(finished, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")

    observation = report()
    speed = auras.active_self_aura(world, POSTHASTE_SPEED)
    result.update(movement=observation, rooted_after=play.rooted,
                  posthaste_aura=auras.reported_aura(speed) if speed is not None and speed[1] >= started else None,
                  rooted_enemies=_webs(play, caster, started) if narrow else [])
    if observation is None:
        return dict(result, status="launch_unconfirmed")
    if observation["status"] != "landed":
        return dict(result, status="airborne" if observation["status"] == "started" else observation["status"])
    return dict(result, status="landed",
                distance_yards=round(math.dist(origin[:2], observation["position"][:2]), 2))


def execute(world, args, positional, options, terrain):
    if (positional or len(args) != len(options) or options.keys() - {"preview", "timeout"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(USAGE)
    emit_data(world, "disengage_result", _run(world, terrain, "preview" in options, timeout))
