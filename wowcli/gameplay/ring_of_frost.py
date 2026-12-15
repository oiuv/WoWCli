"""Place Ring of Frost and read the realm's individual freeze outcomes."""

import math
import struct
import time

from wowcli.gameplay import casting, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL = 113724
OVERRIDE_SUMMON = 140384
RING_ENTRY = 44199
FREEZE = 82691
LOCKOUT = 91264
CAST_RANGE = 30.0
INNER_RADIUS = 4.0
OUTER_RADIUS = 7.25
MAX_HEIGHT = 5.0
DEFAULT_TIMEOUT = 7.0
USAGE = "usage: ring-of-frost [place [at=X,Y,Z|on=TARGET] [preview=1] [timeout=SECONDS]]"


def _rings(world, owner_fields):
    for unit in world.play.objs.values():
        if unit.kind != "unit" or unit.entry != RING_ENTRY or not unit.alive():
            continue
        owner = unit.u64(owner_fields[0]) or unit.u64(owner_fields[1])
        if not owner:
            caster, spell = world.combat_log.summons.get(unit.guid, (0, 0))
            if spell in (SPELL, OVERRIDE_SUMMON):
                owner = caster
        position = unit.position()
        if owner == world.char_guid and position is not None:
            yield unit.guid, {"guid": str(unit.guid), "position": position}


def _band(center, position):
    horizontal = math.dist(center[:2], position[:2])
    height = abs(center[2] - position[2])
    if INNER_RADIUS <= horizontal <= OUTER_RADIUS and height <= MAX_HEIGHT:
        return round(horizontal, 2), round(height, 2)
    return None


def _friendly(world, local_faction, other_faction):
    catalog = world.client_catalog
    if not local_faction or not other_faction:
        return False
    if catalog is None:
        return local_faction == other_faction
    try:
        if not catalog.faction_templates_friendly(local_faction, other_faction):
            return False
        faction = catalog.vendor_faction(other_faction)
    except (OSError, ValueError, struct.error):
        return local_faction == other_faction
    forced = world.reputation.reactions.get(faction)
    if forced is not None:
        return forced >= 4
    reputation = world.reputation.for_faction(world, faction) if faction else None
    return not reputation or not reputation["at_war"]


def _candidates(world, center, faction_field, cast_started=None):
    play = world.play
    local_faction = play.me().u32(faction_field)
    rows = []
    for unit in play.objs.values():
        if unit.kind != "unit" or unit.entry == RING_ENTRY or not unit.alive() or not unit.attackable():
            continue
        position = unit.position()
        limits = _band(center, position) if position is not None else None
        if limits is None or _friendly(world, local_faction, unit.u32(faction_field)):
            continue
        auras = play.combat.snapshot(unit.guid)["auras"]
        slots = play.combat.auras.get(unit.guid, {})
        if any(row["spell_id"] in (FREEZE, LOCKOUT) and row["remaining_ms"] != 0
               and (cast_started is None or slots[row["slot"]][0] < cast_started) for row in auras):
            continue
        distance, height = limits
        rows.append({"guid": str(unit.guid), "entry": unit.entry, "position": position,
                     "distance_yards": distance, "height_delta_yards": height})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _frozen(play, caster, since=None):
    for guid, slots in play.combat.auras.items():
        unit = play.objs.get(guid)
        if unit is None or unit.kind != "unit" or not unit.alive():
            continue
        for aura in play.combat.snapshot(guid)["auras"]:
            if (aura["spell_id"] == FREEZE and aura["caster_guid"] == str(caster) and aura["remaining_ms"] != 0
                    and (since is None or slots[aura["slot"]][0] >= since)):
                yield {"guid": str(guid), "entry": unit.entry, "aura": aura}


def _run(world, action, coordinates, anchor, preview, timeout, owner_fields, faction_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"action": action, "preview": preview, "request_sent": False, "spell_id": SPELL,
              "cast_range_yards": CAST_RANGE, "inner_radius_yards": INNER_RADIUS,
              "outer_radius_yards": OUTER_RADIUS, "max_height_delta_yards": MAX_HEIGHT}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    learned = SPELL in play.known_spells
    result.update(map_id=map_id, learned=learned)
    if action == "state":
        return dict(result, status="observed", rings=list(dict(_rings(world, owner_fields)).values()),
                    frozen=list(_frozen(play, caster)))
    if not learned:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")

    center = coordinates if coordinates is not None else world.pos
    if anchor is not None:
        guid = targeting.resolve(world, anchor)
        unit = play.objs.get(guid)
        if unit is None or unit.kind not in ("unit", "player"):
            return dict(result, status="anchor_not_visible")
        center = world.pos if guid == caster else unit.position()
        if center is None:
            return dict(result, status="position_unavailable")
        result["anchor_guid"] = str(guid)
    distance = math.dist(world.pos, center)
    result.update(center=center, distance_yards=round(distance, 2))
    if distance > CAST_RANGE:
        return dict(result, status="out_of_range")
    override = spell_override(world, SPELL)
    effective = override["spell_id"] if override else SPELL
    result["effective_spell_id"] = effective
    if preview:
        result["candidates"] = _candidates(world, center, faction_field)
    cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    existing = set(dict(_rings(world, owner_fields)))
    sequence = world.combat_log.sequence
    started = time.monotonic()
    cast = world.casts.run(world, SPELL, None, timeout, destination=center, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    ring = None
    candidates = []
    frozen = {}
    misses = {}

    def observed():
        nonlocal ring, candidates
        if not same_session():
            return True
        active = dict(_rings(world, owner_fields))
        if ring is None:
            ring = next((row for guid, row in active.items() if guid not in existing), None)
            if ring is None:
                return False
            candidates = _candidates(world, ring["position"], faction_field, started)
        for row in _frozen(play, caster, started):
            frozen[row["guid"]] = row
        for row in reversed(world.combat_log.events):
            if row["sequence"] <= sequence:
                break
            if row["type"] == "miss" and row["spell_id"] == FREEZE and row["source_guid"] == str(caster):
                misses.setdefault(row["target_guid"], row)
        return (int(ring["guid"]) not in active
                or all(row["guid"] in frozen or row["guid"] in misses for row in candidates))

    play._wait(observed, max(0.0, started + timeout - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if ring is None:
        return dict(result, status="ring_unconfirmed")
    missing = [row["guid"] for row in candidates if row["guid"] not in frozen and row["guid"] not in misses]
    any_unfrozen = any(row["guid"] not in frozen for row in candidates)
    status = ("partially_frozen" if any_unfrozen else "frozen") if frozen else "placed"
    return dict(result, status=status, ring=ring, candidates=candidates, frozen=list(frozen.values()),
                misses=list(misses.values()), unconfirmed_guids=missing)


def execute(world, args, positional, options, owner_fields, faction_field):
    if (positional not in ([], ["place"]) or (not positional and options)
            or len(args) != len(positional) + len(options) or set(options) - {"at", "on", "preview", "timeout"}
            or {"at", "on"} <= options.keys() or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("ring-of-frost timeout must be finite and positive")
    coordinates = casting.ground_destination(options["at"]) if "at" in options else None
    emit_data(world, "ring_of_frost", _run(world, positional[0] if positional else "state", coordinates,
                                         options.get("on"), "preview" in options, timeout, owner_fields, faction_field))
