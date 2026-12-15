"""Place Anti-Magic Zone and observe the protection on nearby teammates."""

import math
import time

from wowcli.gameplay import auras, casting, damage_observation, group_healing, spell_areas, targeting
from wowcli.session import emit_data


SPELL = 51052
ENTRY = 1193
PROTECTION = 145629
# Build 18414 spell range and spell_areatrigger_template entry 1193.
CAST_RANGE = 30.0
RADIUS = 6.5
DEFAULT_TIMEOUT = 5.0
DEFAULT_WAIT = 3.0
USAGE = "usage: anti-magic-zone [place [at=X,Y,Z|on=TARGET] [preview=1] [timeout=SECONDS] [wait=SECONDS]]"


def _zones(play):
    for obj in play.objs.values():
        if obj.kind == "area-trigger" and obj.entry == ENTRY and obj.u32(spell_areas.SPELL_ID) == SPELL:
            position = obj.position()
            if position is not None:
                yield obj, dict(spell_areas.describe(obj), guid=str(obj.guid), position=position)


def _observe(world, same_session, zone, center, started, sequence, wait):
    play, log = world.play, world.combat_log
    protected, damage, overlaps = {}, [], set()
    end_reason = "window_elapsed"

    def collect():
        nonlocal sequence, end_reason
        if not same_session():
            return True
        if play.objs.get(zone.guid) is not zone:
            end_reason = "zone_ended"
            return True
        other_centers = [row["position"] for obj, row in _zones(play) if obj is not zone]
        candidates = group_healing.preview_candidates(world, group_healing.group_members(world), center, RADIUS)
        active_since = {}
        for candidate in candidates:
            guid = int(candidate["guid"])
            current = auras.observed_aura(play.combat.auras.get(guid, {}), PROTECTION, guid)
            if current is None or current[1] < started:
                continue
            unit = play.objs[guid]
            position = world.pos if guid == world.char_guid else unit.position()
            if any(math.dist(position, other) < RADIUS + unit.combat_reach for other in other_centers):
                overlaps.add(candidate["guid"])
                continue
            aura = auras.reported_aura(current)
            if aura["remaining_ms"] == 0:
                continue
            protected[candidate["guid"]] = dict(candidate, aura=aura)
            active_since[candidate["guid"]] = int((current[1] - log.started) * 1000)

        for event in log.events:
            if event["sequence"] <= sequence or event["type"] != "damage":
                continue
            since = active_since.get(event["target_guid"])
            if since is None or event["time_ms"] < since:
                continue
            if event["method"] == "periodic" or event["method"] in damage_observation.DIRECT_METHODS:
                damage.append(event)
        sequence = log.sequence
        return False

    play._wait(collect, wait, step=0.05)
    return {"effect_status": "observed" if protected else "unconfirmed", "observation_end": end_reason,
            "protected": list(protected.values()), "overlapping_guids": sorted(overlaps), "damage": damage}


def _run(world, place, coordinates, anchor, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"action": "place" if place else "state", "spell_id": SPELL, "preview": preview,
              "request_sent": False, "map_id": map_id, "cast_range_yards": CAST_RANGE, "radius_yards": RADIUS}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    result["learned"] = SPELL in play.known_spells

    def owned_zones():
        return [(obj, row) for obj, row in _zones(play) if obj.u64(spell_areas.CASTER) == caster]

    if not place:
        return dict(result, status="observed", zones=[row for _, row in owned_zones()])
    if not result["learned"]:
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
    if preview:
        result["candidates"] = group_healing.preview_candidates(
            world, group_healing.group_members(world), center, RADIUS)
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=preview)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    previous = {obj.guid for obj, _ in owned_zones()}
    started, sequence = time.monotonic(), world.combat_log.sequence
    cast = world.casts.run(world, SPELL, None, timeout, destination=center, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    placement = None

    def placed():
        nonlocal placement
        if not same_session():
            return True
        placement = next(((obj, row) for obj, row in owned_zones() if obj.guid not in previous), None)
        return placement is not None

    play._wait(placed, max(0.0, started + timeout - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if placement is None:
        return dict(result, status="zone_unconfirmed", zone=None)
    zone, detail = placement
    snapshot = _observe(world, same_session, zone, detail["position"], started, sequence, wait)
    if not same_session():
        return dict(result, status="session_changed")
    return dict(result, status="placed", zone=detail, **snapshot)


def execute(world, args, positional, options):
    if (positional not in ([], ["place"]) or (not positional and options)
            or len(args) != len(positional) + len(options)
            or set(options) - {"at", "on", "preview", "timeout", "wait"}
            or {"at", "on"} <= options.keys() or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", DEFAULT_WAIT))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("anti-magic-zone requires a finite positive timeout and a finite nonnegative wait")
    coords = casting.ground_destination(options["at"]) if "at" in options else None
    result = _run(world, bool(positional), coords, options.get("on"), "preview" in options, timeout, wait)
    emit_data(world, "anti_magic_zone", result)
