"""Cast Leap of Faith and confirm the group's server-driven movement."""

import math
import time

from wowcli.gameplay import spell_info, targeting
from wowcli.session import emit_data


SPELL = 73325
# Build 18414 movement spline flag used by the jump spell 110726.
PARABOLIC = 0x02000000
FRIENDLY_RANGE = {"min": 0.0, "max": 40.0}
LANDING_RADIUS = 5.0
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: leap-of-faith NAME_OR_GUID|@party1 [preview=1] [timeout=SECONDS]"


def _pull(world, token, preview, timeout):
    play, caster, map_id, origin = world.play, world.char_guid, world.map_id, world.pos
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or origin is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    guid = targeting.resolve(world, token)
    obj = play.objs.get(guid)
    if obj is None or obj.kind != "player" or (start := obj.position()) is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), caster_position=origin, target_start=start, map_id=map_id)
    if guid == caster:
        return dict(result, status="self_target")
    group = world.party.group
    member = next((row for row in group["members"] if row["guid"] == str(guid)), None) if group else None
    if member is None:
        return dict(result, status="outside_group")
    result["target_name"] = member["name"]
    if not obj.alive():
        return dict(result, status="target_dead")

    distance = math.dist(origin, start)
    reach = me.combat_reach + obj.combat_reach
    bounds = spell_info.range_bounds(distance, reach, 0, FRIENDLY_RANGE, SPELL)
    result.update(distance_yards=round(distance, 2), range=bounds)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if cooldown := play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                   include_spell_estimates=preview):
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    previous = obj.spline
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    movement = None

    def arrived():
        nonlocal movement
        now = time.time()
        spline = obj.spline
        if (spline is not None and spline is not previous and spline.flags & PARABOLIC
                and spline.dur > 0 and math.dist(spline.pts[-1], origin) <= LANDING_RADIUS):
            movement = spline
        position = obj.position(now)
        if (movement is not None and now >= movement.end_t() and position is not None
                and math.dist(position, movement.pts[-1]) <= 1.0):
            return position
        return None

    play._wait(lambda: not same_session() or play.objs.get(guid) is not obj or arrived() is not None,
               max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not obj:
        return dict(result, status="target_left_view")
    landing = arrived()
    if landing is None:
        return dict(result, status="movement_unconfirmed", spline_seen=movement is not None)
    return dict(result, status="landed", landing={"position": landing, "spline_start": movement.pts[0],
                                                 "spline_destination": movement.pts[-1],
                                                 "duration_ms": movement.dur})


def execute(world, args, positional, options):
    if (len(positional) != 1 or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("leap-of-faith timeout must be finite and positive")
    emit_data(world, "leap_of_faith_result", _pull(world, positional[0], "preview" in options, timeout))
