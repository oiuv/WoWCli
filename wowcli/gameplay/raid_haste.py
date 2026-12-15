"""Observe and confirm player-cast raid haste and its shared exhaustion."""

import math
import time

from wowcli.session import emit_data


CASTS = {
    2825: ("Bloodlust", 57724),
    32182: ("Heroism", 57723),
    80353: ("Time Warp", 80354),
}
HASTE = {**{spell: name for spell, (name, _) in CASTS.items()},
         90355: "Ancient Hysteria", 146555: "Drums of Rage"}
LOCKOUTS = {57723: "Exhaustion", 57724: "Sated", 80354: "Temporal Displacement", 95809: "Insanity"}
# All three player spells use SpellRadius row 12 at build 18414.
RADIUS = 100.0
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: raid-haste [cast [preview=1] [timeout=SECONDS]]"


def _roster(world):
    group = world.party.group
    members = {int(member["guid"]): member for member in group["members"]} if group else {}
    members.setdefault(world.char_guid, {"name": world.char_name, "online": True})
    return members


def _effects(snapshot, names):
    return [dict(aura, name=names[aura["spell_id"]]) for aura in snapshot["auras"]
            if aura["spell_id"] in names and aura["remaining_ms"] != 0]


def _member_state(world, guid, member):
    play = world.play
    unit = play.objs.get(guid)
    visible = unit is not None and unit.kind == "player"
    is_self = guid == world.char_guid
    position = world.pos if is_self else unit.position() if visible else None
    distance = math.dist(world.pos, position) if world.pos is not None and position is not None else None
    aura_state = play.combat.snapshot(guid) if visible else {"aura_baseline_received": False, "auras": []}
    lockouts = _effects(aura_state, LOCKOUTS)
    baseline = aura_state["aura_baseline_received"]
    dead = play.is_dead() if is_self else visible and unit.max_health > 0 and not unit.alive()
    outside_radius = distance is not None and distance >= RADIUS + unit.combat_reach
    if not member["online"]:
        eligibility = "offline"
    elif not visible:
        eligibility = "not_visible"
    elif dead:
        eligibility = "dead"
    elif lockouts:
        eligibility = "exhausted"
    elif outside_radius:
        eligibility = "out_of_range"
    elif not baseline or distance is None or not unit.max_health:
        eligibility = "unknown"
    else:
        eligibility = "eligible"
    return {"guid": str(guid), "name": member["name"], "self": is_self, "eligibility": eligibility,
            "distance_yards": round(distance, 2) if distance is not None else None,
            "aura_baseline_received": baseline, "haste": _effects(aura_state, HASTE), "lockouts": lockouts}


def _effects_with_stamps(combat, guid, spell, lockout):
    effects = _effects(combat.snapshot(guid), {spell: HASTE[spell], lockout: LOCKOUTS[lockout]})
    slots = combat.auras.get(guid, {})
    return {(aura["spell_id"], aura["slot"]): (slots[aura["slot"]][0], aura) for aura in effects}


def _run(world, cast_requested, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"preview": preview, "request_sent": False, "radius_yards": RADIUS, "spell": None, "members": []}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")

    members = _roster(world)
    result["members"] = [_member_state(world, guid, member) for guid, member in members.items()]
    spell = next((spell for spell in CASTS if spell in play.known_spells), None)
    if spell is not None:
        name, lockout = CASTS[spell]
        result["spell"] = {"spell_id": spell, "name": name, "lockout_spell_id": lockout}
    if not cast_requested:
        return dict(result, status="observed")
    if spell is None:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    if all(row["eligibility"] in {"offline", "dead", "exhausted", "out_of_range"} for row in result["members"]):
        return dict(result, status="no_eligible_targets")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return (dict(result, status="cooldown", cooldown=cooldown) if cooldown
                else dict(result, status="ready"))

    observed_effects = {}
    before = {guid: _effects_with_stamps(play.combat, guid, spell, lockout) for guid in members}
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    hits = set(cast["hits"])
    expected = {guid for guid in members if str(guid) in hits}

    def observed():
        if not same_session():
            return True
        for guid in members:
            if (unit := play.objs.get(guid)) is None or unit.kind != "player":
                continue
            seen = observed_effects.setdefault(guid, {})
            for key, (stamp, aura) in _effects_with_stamps(play.combat, guid, spell, lockout).items():
                if key in before[guid] and stamp == before[guid][key][0]:
                    continue
                if key[0] == spell and aura["caster_guid"] != str(caster):
                    continue
                seen[key[0]] = aura
        return bool(expected) and all(len(observed_effects.get(guid, ())) == 2 for guid in expected)

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    observed()
    recipients = [{"guid": str(guid), "name": members[guid]["name"], "haste": effects[spell], "lockout": effects[lockout]}
                  for guid, effects in observed_effects.items() if len(effects) == 2]
    unconfirmed = [str(guid) for guid in members
                   if (guid in expected or observed_effects.get(guid)) and len(observed_effects.get(guid, ())) != 2]
    result.update(recipients=recipients, unconfirmed_guids=unconfirmed)
    if not recipients:
        return dict(result, status="auras_unconfirmed")
    return dict(result, status="partially_confirmed" if unconfirmed else "applied")


def execute(world, args, positional, options):
    if (positional not in ([], ["cast"]) or (args and not positional) or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("raid-haste timeout must be finite and positive")
    emit_data(world, "raid_haste", _run(world, bool(positional), "preview" in options, timeout))
