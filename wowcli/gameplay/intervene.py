"""Confirm Intervene or Safeguard movement and the protection applied to an ally."""

import math
import time

from wowcli.gameplay import spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


INTERVENE = 3411
INTERVENE_AURA = 147833
SAFEGUARD = 114029
SAFEGUARD_REDUCTION = 46947
FRIENDLY_RANGE = {"min": 0.0, "max": 25.0}
NEAR = 5.0
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: intervene NAME_OR_GUID|@party1 [preview=1] [timeout=SECONDS]"


def _protection(world, guid, expected):
    play = world.play
    slots = play.combat.auras.get(guid, {})
    return {aura["spell_id"]: (slots[aura["slot"]][0], aura)
            for aura in play.combat.snapshot(guid)["auras"]
            if aura["spell_id"] in expected and aura["caster_guid"] == str(world.char_guid)
            and aura["remaining_ms"] != 0}


def _run(world, token, preview, timeout):
    play, caster, map_id, origin = world.play, world.char_guid, world.map_id, world.pos
    result = {"preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or origin is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    spell = next((entry for entry in (INTERVENE, SAFEGUARD) if entry in play.known_spells), None)
    if spell is None:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    replacement = spell_override(world, spell) if spell == INTERVENE else None
    if not replacement and SAFEGUARD in play.known_spells:
        spell = SAFEGUARD
    effective = replacement["spell_id"] if replacement else spell
    expected = (SAFEGUARD, SAFEGUARD_REDUCTION) if effective == SAFEGUARD else (INTERVENE_AURA,)
    result.update(spell_id=effective, requested_spell_id=spell)

    guid = targeting.resolve(world, token)
    ally = play.objs.get(guid)
    if ally is None or ally.kind != "player" or (destination := ally.position()) is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), caster_start=origin, target_start=destination, map_id=map_id)
    if guid == caster:
        return dict(result, status="self_target")
    group = world.party.group
    member = next((row for row in group["members"] if row["guid"] == str(guid)), None) if group else None
    if member is None:
        return dict(result, status="outside_group")
    result["target_name"] = member["name"]
    if not ally.alive():
        return dict(result, status="target_dead")

    distance = math.dist(origin, destination)
    bounds = spell_info.range_bounds(distance, me.combat_reach + ally.combat_reach, 0, FRIENDLY_RANGE, ally.entry)
    result.update(distance_yards=round(distance, 2), range=bounds)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if cooldown := play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                   include_spell_estimates=preview):
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    previous = me.spline
    before = _protection(world, guid, expected)
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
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
    applied = {}

    def observed():
        nonlocal movement
        position = ally.position()
        spline = me.spline
        if (spline is not None and spline is not previous and spline.dur > 0 and position is not None
                and math.dist(spline.pts[-1], position) <= NEAR):
            movement = spline
        fresh = _protection(world, guid, expected)
        for aura, (stamp, data) in fresh.items():
            if aura not in before or stamp != before[aura][0]:
                applied[aura] = data
        if world.pos is None or position is None or math.dist(world.pos, position) > NEAR:
            return False
        return (distance <= NEAR if movement is None else
                time.time() >= movement.end_t() and play.own_spline is None
                and math.dist(world.pos, movement.pts[-1]) <= 1.0)

    def complete():
        return not same_session() or play.objs.get(guid) is not ally or observed() and len(applied) == len(expected)

    play._wait(complete, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not ally:
        return dict(result, status="target_left_view")
    arrived = observed()
    current = _protection(world, guid, expected)
    result.update(caster_position=world.pos, target_position=ally.position(),
                  arrived=arrived, protection=[dict(data, active=aura in current) for aura, data in applied.items()])
    if movement is not None:
        result["charge"] = {"start": movement.pts[0], "destination": movement.pts[-1], "duration_ms": movement.dur}
    if not arrived:
        return dict(result, status="movement_unconfirmed")
    return dict(result, status="protected" if len(applied) == len(expected) else "protection_unconfirmed")


def execute(world, args, positional, options):
    if (len(positional) != 1 or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("intervene timeout must be finite and positive")
    emit_data(world, "intervene_result", _run(world, positional[0], "preview" in options, timeout))
