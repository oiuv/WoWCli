"""Place Shadowfury and confirm each enemy's stun from realm observations."""

import math
import time

from wowcli.gameplay import auras, casting, reactions, targeting
from wowcli.session import emit_data


# Build 18414: SpellRange 4, SpellRadius 14, and a three-second stun.
SPELL, CAST_RANGE, RADIUS, STUN_MS = 30283, 30.0, 8.0, 3000
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: shadowfury status | shadowfury [at=X,Y,Z|on=TARGET] [preview=1] [timeout=SECONDS]"


def _candidates(world, center, reaction_fields):
    relation = reactions.Reactions(world, reaction_fields)
    rows = []
    for unit in world.play.objs.values():
        if unit.kind != "unit" or not unit.alive() or not unit.attackable():
            continue
        position = unit.position()
        if position is None:
            continue
        distance = math.dist(center, position)
        if distance < RADIUS + unit.combat_reach and relation.describe(unit)["from_you"]["reaction"] != "friendly":
            rows.append({"guid": str(unit.guid), "entry": unit.entry, "distance_yards": round(distance, 2)})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _stuns(world, since=None):
    play = world.play
    for guid, slots in play.combat.auras.items():
        unit = play.objs.get(guid)
        if unit is None or unit.kind != "unit" or not unit.alive():
            continue
        observed = auras.observed_aura(slots, SPELL, world.char_guid)
        if observed is None or (since is not None and observed[1] < since):
            continue
        report = auras.reported_aura(observed)
        if report["remaining_ms"] != 0:
            yield {"guid": str(guid), "entry": unit.entry, "aura": report}


def _run(world, status_only, center, anchor, preview, timeout, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False, "map_id": map_id,
              "radius_yards": RADIUS, "cast_range_yards": CAST_RANGE, "base_stun_ms": STUN_MS}
    if player is None or map_id is None or world.pos is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    learned = SPELL in play.known_spells if play.spellbook_seen else None
    result["learned"] = learned
    if status_only:
        return dict(result, status="observed", stunned=list(_stuns(world)))
    if not learned:
        return dict(result, status="spellbook_unavailable" if learned is None else "spell_not_learned")
    if play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    if anchor is not None:
        guid = targeting.resolve(world, anchor)
        unit = play.objs.get(guid)
        if unit is None or unit.kind not in ("unit", "player"):
            return dict(result, status="anchor_not_visible")
        result["anchor_guid"] = str(guid)
        center = world.pos if guid == caster else unit.position()
        if center is None:
            return dict(result, status="position_unavailable")
    if center is None:
        center = world.pos
    distance = math.dist(world.pos, center)
    result.update(center=center, distance_yards=round(distance, 2))
    if distance >= CAST_RANGE:
        return dict(result, status="out_of_range")
    if preview:
        result["candidates"] = _candidates(world, center, reaction_fields)

    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    started = time.monotonic()
    cast = world.casts.run(world, SPELL, None, timeout, destination=center, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    hits = set(cast["hits"]) - {str(caster)}
    misses = [row for row in cast["misses"] if row["guid"] != str(caster)]
    stunned = {}

    def collect():
        if not same_context():
            return True
        for row in _stuns(world, started):
            stunned[row["guid"]] = row
        return hits <= stunned.keys()

    play._wait(collect, max(0.0, started + timeout - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    missing = sorted(hits - stunned.keys())
    if stunned:
        outcome = "partially_stunned" if misses or missing else "stunned"
    else:
        outcome = "no_stun_observed" if hits or misses else "no_targets"
    return dict(result, status=outcome, hit_guids=sorted(hits), stunned=list(stunned.values()),
                misses=misses, unconfirmed_guids=missing)


def execute(world, args, positional, options, reaction_fields):
    if args == ["status"]:
        emit_data(world, "shadowfury", _run(world, True, None, None, False, DEFAULT_TIMEOUT, reaction_fields))
        return
    if (positional or len(args) != len(options) or options.keys() - {"at", "on", "preview", "timeout"}
            or {"at", "on"} <= options.keys() or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("shadowfury timeout must be finite and positive")
    center = casting.ground_destination(options["at"]) if "at" in options else None
    result = _run(world, False, center, options.get("on"), "preview" in options, timeout, reaction_fields)
    emit_data(world, "shadowfury", result)
