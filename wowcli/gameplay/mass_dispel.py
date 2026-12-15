"""Place Mass Dispel and collect its friendly and hostile dispel logs."""

import math
import time

from wowcli.gameplay import auras, casting, targeting
from wowcli.session import emit_data


SPELL = 32375
HOSTILE_EFFECT = 32592
CAST_RANGE = 30.0
RADIUS = 15.0
DEFAULT_TIMEOUT = 6.0
USAGE = "usage: mass-dispel at=X,Y,Z|NAME_OR_GUID|@party1|self [preview=1] [timeout=SECONDS]"


def _preview_units(world, center, target_field):
    group = world.party.group
    party = {int(row["guid"]): row["name"] for row in group["members"]} if group else {}
    party[world.char_guid] = world.char_name
    metadata = {}
    units = []
    for guid, unit in world.play.objs.items():
        if unit.kind not in ("unit", "player") or not unit.alive():
            continue
        position = world.pos if guid == world.char_guid else unit.position()
        if position is None:
            continue
        distance = math.dist(center, position)
        if distance >= RADIUS + unit.combat_reach:
            continue
        if guid in party:
            relation, side = "party", "harmful"
        elif unit.attackable() and unit.u64(target_field) in party:
            relation, side = "attacking_party", "helpful"
        else:
            relation, side = "other", None
        matches, baseline, missing = auras.matching(world, guid, metadata, side=side, dispel="magic")
        if matches or guid in party:
            units.append({"guid": str(guid), "entry": unit.entry, "name": party.get(guid),
                          "observed_relation": relation, "distance_yards": round(distance, 2),
                          "aura_baseline_received": baseline, "unknown_dispel_count": missing, "magic_auras": matches})
    return sorted(units, key=lambda row: (row["distance_yards"], row["guid"]))


def _run(world, token, coordinates, preview, timeout, target_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False, "radius_yards": RADIUS}
    if (play.me() is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if token is not None:
        guid = targeting.resolve(world, token)
        unit = play.objs.get(guid)
        if unit is None or unit.kind not in ("unit", "player"):
            return dict(result, status="anchor_not_visible")
        coordinates = world.pos if guid == caster else unit.position()
        if coordinates is None:
            return dict(result, status="position_unavailable")
        result["anchor_guid"] = str(guid)
    distance = math.dist(world.pos, coordinates)
    result.update(map_id=map_id, center=coordinates, distance_yards=round(distance, 2), cast_range_yards=CAST_RANGE)
    if distance >= CAST_RANGE:
        return dict(result, status="out_of_range")
    if preview:
        result["units"] = _preview_units(world, coordinates, target_field)
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return (dict(result, status="cooldown", cooldown=cooldown) if cooldown
                else dict(result, status="ready"))

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    deadline = time.monotonic() + timeout
    with world.dispels.record_cast(caster, (SPELL, HOSTILE_EFFECT)) as logs:
        cast = world.casts.run(world, SPELL, None, timeout, destination=coordinates, check_cooldown=True)
        result.update(cast=cast, request_sent=cast["status"] != "cooldown", logs=logs)
        if cast["status"] == "executed" and same_session():
            # Each affected unit produces its own log. Allow later packets from this cast to arrive.
            play._wait(lambda: not same_session(), max(0.0, min(1.0, deadline - time.monotonic())), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    succeeded = any(row["status"] == "dispelled" for row in logs)
    failed = any(row["status"] == "failed" for row in logs)
    if succeeded:
        return dict(result, status="partially_dispelled" if failed else "dispelled")
    return dict(result, status="failed" if failed else "unconfirmed")


def execute(world, args, positional, options, target_field):
    if (len(positional) + ("at" in options) != 1 or len(args) != len(positional) + len(options)
            or set(options) - {"at", "preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("mass-dispel timeout must be finite and positive")
    center = casting.ground_destination(options["at"]) if "at" in options else None
    token = positional[0] if positional else None
    emit_data(world, "mass_dispel", _run(world, token, center, "preview" in options, timeout, target_field))
