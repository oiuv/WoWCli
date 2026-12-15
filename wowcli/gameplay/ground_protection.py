"""Place protective ground spells and observe their recipient auras."""

import math
import time
from dataclasses import dataclass

from wowcli.gameplay import auras, casting, damage_observation, group_healing, spell_areas, targeting
from wowcli.session import emit_data


@dataclass(frozen=True)
class GroundSpell:
    spell_id: int
    entry: int
    protection: int
    cast_range: float
    radius: float
    group_only: bool


# Build 18414 SpellRange and spell_areatrigger_template.
SPELLS = {
    "anti-magic-zone": GroundSpell(51052, 1193, 145629, 30.0, 6.5, group_only=True),
    "power-word-barrier": GroundSpell(62618, 1489, 81782, 40.0, 6.5, group_only=False),
}
DEFAULT_TIMEOUT = 5.0
DEFAULT_WAIT = 3.0
USAGE = "usage: {} [place [at=X,Y,Z|on=TARGET] [preview=1] [timeout=SECONDS] [wait=SECONDS]]"


def _zones(play, spell):
    for obj in play.objs.values():
        if obj.kind == "area-trigger" and obj.entry == spell.entry and obj.u32(spell_areas.SPELL_ID) == spell.spell_id:
            position = obj.position()
            if position is not None:
                yield obj, dict(spell_areas.describe(obj), guid=str(obj.guid), position=position)


def _inside(spell, center, position, reach):
    if spell.group_only:
        return math.dist(center, position) < spell.radius + reach
    # The Barrier realm script checks horizontal range and a separate height limit.
    return (abs(center[2] - position[2]) <= 10
            and math.dist(center[:2], position[:2]) <= spell.radius + reach)


def _candidates(world, spell, center, *, preview_faction_field=None):
    members = group_healing.group_members(world)
    if spell.group_only:
        return group_healing.preview_candidates(world, members, center, spell.radius)

    play = world.play
    faction = play.me().u32(preview_faction_field) if preview_faction_field is not None else None
    rows = []
    for guid, unit in play.objs.items():
        if unit.kind not in ("player", "unit") or not unit.alive():
            continue
        position = world.pos if guid == world.char_guid else unit.position()
        if position is None or not _inside(spell, center, position, unit.combat_reach):
            continue
        if (faction is not None and guid not in members
                and not targeting.known_friendly(world, faction, unit.u32(preview_faction_field))):
            continue
        member = members.get(guid)
        name = member["name"] if member else world.social.names.get(guid)
        rows.append({"guid": str(guid), "entry": unit.entry, "name": name, "kind": unit.kind,
                     "group_member": member is not None,
                     "distance_from_anchor": round(math.dist(center[:2], position[:2]), 2)})
    return sorted(rows, key=lambda row: (row["distance_from_anchor"], row["guid"]))


def _observe(world, spell, same_session, zone, center, started, sequence, wait):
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
        other_centers = [row["position"] for obj, row in _zones(play, spell) if obj is not zone]
        candidates = _candidates(world, spell, center)
        active_since = {}
        for candidate in candidates:
            guid = int(candidate["guid"])
            current = auras.observed_aura(play.combat.auras.get(guid, {}), spell.protection, guid)
            if current is None or current[1] < started:
                continue
            unit = play.objs[guid]
            position = world.pos if guid == world.char_guid else unit.position()
            if any(_inside(spell, other, position, unit.combat_reach) for other in other_centers):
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


def _run(world, spell, place, coordinates, anchor, preview, timeout, wait, faction_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"action": "place" if place else "state", "spell_id": spell.spell_id, "preview": preview,
              "request_sent": False, "map_id": map_id, "cast_range_yards": spell.cast_range,
              "radius_yards": spell.radius}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    result["learned"] = spell.spell_id in play.known_spells

    def owned_zones():
        return [(obj, row) for obj, row in _zones(play, spell) if obj.u64(spell_areas.CASTER) == caster]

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
    if distance > spell.cast_range:
        return dict(result, status="out_of_range")
    if preview:
        result["candidates"] = _candidates(world, spell, center, preview_faction_field=faction_field)
    cooldown = play.combat.blocking_cooldown(caster, spell_id=spell.spell_id, catalog=world.client_catalog,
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
    cast = world.casts.run(world, spell.spell_id, None, timeout, destination=center, check_cooldown=True)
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
    snapshot = _observe(world, spell, same_session, zone, detail["position"], started, sequence, wait)
    if not same_session():
        return dict(result, status="session_changed")
    return dict(result, status="placed", zone=detail, **snapshot)


def execute(world, verb, args, positional, options, faction_field):
    if (positional not in ([], ["place"]) or (not positional and options)
            or len(args) != len(positional) + len(options)
            or set(options) - {"at", "on", "preview", "timeout", "wait"}
            or {"at", "on"} <= options.keys() or options.get("preview", "1") != "1"):
        raise ValueError(USAGE.format(verb))
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", DEFAULT_WAIT))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError(f"{verb} requires a finite positive timeout and a finite nonnegative wait")
    coords = casting.ground_destination(options["at"]) if "at" in options else None
    result = _run(world, SPELLS[verb], bool(positional), coords, options.get("on"),
                  "preview" in options, timeout, wait, faction_field)
    emit_data(world, verb.replace("-", "_"), result)
