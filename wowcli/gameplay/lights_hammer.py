"""Place Light's Hammer and report the effects of Arcing Light."""

import math
import time

from wowcli.gameplay import casting, combat_log, group_healing, targeting
from wowcli.session import emit_data


SPELL = 114158
SUMMON = 122773
ENTRY = 59738
DAMAGE = 114919
HEAL = 119952
SLOW_MASK = 1 << 1
CAST_RANGE = 30.0
RADIUS = 10.0
DEFAULT_TIMEOUT = 6.0
DEFAULT_WAIT = 5.0
USAGE = "usage: lights-hammer [place [at=X,Y,Z|on=TARGET] [preview=1] [timeout=SECONDS] [wait=SECONDS]]"


def _hammers(world, owner_fields):
    caster = world.char_guid
    for obj in world.play.objs.values():
        if obj.kind != "unit" or obj.entry != ENTRY or not obj.alive():
            continue
        if combat_log.summon_owner(world.combat_log, obj, owner_fields, (SPELL, SUMMON)) != caster:
            continue
        position = obj.position()
        if position is not None:
            yield obj.guid, {"guid": str(obj.guid), "owner_guid": str(caster), "position": position}


def _slowed(play, caster, since=None):
    for guid, slots in play.combat.auras.items():
        unit = play.objs.get(guid)
        if unit is None or unit.kind != "unit" or not unit.alive():
            continue
        for aura in play.combat.snapshot(guid)["auras"]:
            if (aura["spell_id"] == DAMAGE and aura["caster_guid"] == str(caster)
                    and aura["effect_mask"] & SLOW_MASK and aura["remaining_ms"] != 0
                    and (since is None or slots[aura["slot"]][0] >= since)):
                yield {"guid": str(guid), "entry": unit.entry, "aura": aura}


def _damage_candidates(world, center, faction_field):
    faction = world.play.me().u32(faction_field)
    rows = []
    for unit in world.play.objs.values():
        if unit.kind != "unit" or unit.entry == ENTRY or not unit.alive() or not unit.attackable():
            continue
        position = unit.position()
        if position is None:
            continue
        distance = math.dist(center, position)
        if (distance < RADIUS + unit.combat_reach
                and not targeting.known_friendly(world, faction, unit.u32(faction_field))):
            rows.append({"guid": str(unit.guid), "entry": unit.entry, "distance_yards": round(distance, 2)})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _run(world, action, coordinates, anchor, preview, timeout, wait, owner_fields, faction_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"action": action, "preview": preview, "request_sent": False, "spell_id": SPELL,
              "cast_range_yards": CAST_RANGE, "radius_yards": RADIUS}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    learned = SPELL in play.known_spells
    result.update(map_id=map_id, learned=learned)
    if action == "state":
        return dict(result, status="observed", hammers=list(dict(_hammers(world, owner_fields)).values()),
                    slowed=list(_slowed(play, caster)))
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
    if preview:
        result["healing_candidates"] = group_healing.preview_candidates(
            world, group_healing.group_members(world), center, RADIUS)
        result["damage_candidates"] = _damage_candidates(world, center, faction_field)
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    existing = {guid for guid, _ in _hammers(world, owner_fields)}
    sequence = world.combat_log.sequence
    started = time.monotonic()
    cast = world.casts.run(world, SPELL, None, timeout, destination=center, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    hammer = None

    def placed():
        nonlocal hammer
        if not same_session():
            return True
        hammer = next((row for guid, row in _hammers(world, owner_fields) if guid not in existing), None)
        return hammer is not None

    play._wait(placed, max(0.0, started + timeout - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")

    slowed = {}

    def collect():
        if not same_session():
            return True
        for row in _slowed(play, caster, started):
            slowed[row["guid"]] = row
        return int(hammer["guid"]) not in play.objs

    if hammer is not None:
        play._wait(collect, wait, step=0.1)
        if not same_session():
            return dict(result, status="session_changed")
    caster_guid = str(caster)
    heals, damage = [], []
    for row in world.combat_log.events:
        if row["sequence"] <= sequence or row["source_guid"] != caster_guid:
            continue
        if row["type"] == "heal" and row["spell_id"] == HEAL:
            heals.append(row)
        elif row["type"] == "damage" and row["spell_id"] == DAMAGE:
            damage.append(row)
    return dict(result, status="placed" if hammer else "summon_unconfirmed", hammer=hammer,
                effect_status="observed" if heals or damage or slowed else "unconfirmed",
                heals=heals, healing=combat_log.healing_totals(heals), damage=damage,
                effective_damage=sum(row["effective_amount"] for row in damage), slowed=list(slowed.values()))


def execute(world, args, positional, options, owner_fields, faction_field):
    if (positional not in ([], ["place"]) or (not positional and options)
            or len(args) != len(positional) + len(options)
            or set(options) - {"at", "on", "preview", "timeout", "wait"}
            or {"at", "on"} <= options.keys() or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", DEFAULT_WAIT))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("lights-hammer timeout must be positive and wait must be nonnegative")
    coordinates = casting.ground_destination(options["at"]) if "at" in options else None
    emit_data(world, "lights_hammer", _run(world, positional[0] if positional else "state", coordinates,
                                          options.get("on"), "preview" in options, timeout, wait,
                                          owner_fields, faction_field))
