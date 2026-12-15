"""Preview and verify the targeted and splash effects of Holy Prism."""

import math
import struct
import time

from wowcli.gameplay import combat_log, group_healing, spell_info, targeting
from wowcli.session import emit_data


SPELL = 114165
ALLY_EFFECT = 114871
ENEMY_EFFECT = 114852
CAST_RANGE = 40.0
SPLASH_RADIUS = 15.0
MAX_SPLASH_TARGETS = 5
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: holy-prism TARGET [preview=1] [timeout=SECONDS]"


def _relation(world, unit, group, caster_faction, faction_field):
    if unit.guid in group:
        return "ally"
    faction = unit.u32(faction_field)
    if targeting.known_friendly(world, caster_faction, faction):
        return "ally"
    if world.client_catalog is not None and unit.attackable():
        try:
            if world.client_catalog.faction_templates_relation(caster_faction, faction) == "hostile":
                return "enemy"
        except (OSError, ValueError, struct.error):
            pass
    return "unknown"


def _candidates(world, anchor, center, anchor_relation, group, faction_field):
    caster_faction = world.play.me().u32(faction_field)
    rows = []
    for unit in world.play.objs.values():
        if unit.guid == anchor.guid or unit.kind not in ("unit", "player") or not unit.alive():
            continue
        position = world.pos if unit.guid == world.char_guid else unit.position()
        if position is None:
            continue
        distance = math.dist(center, position)
        if distance >= SPLASH_RADIUS + unit.combat_reach:
            continue
        relation = _relation(world, unit, group, caster_faction, faction_field)
        if relation == anchor_relation and relation != "unknown":
            continue
        if anchor_relation == "ally" and not unit.attackable():
            continue
        rows.append({"guid": str(unit.guid), "entry": unit.entry, "relation": relation,
                     "name": group.get(unit.guid, {}).get("name"), "distance_yards": round(distance, 2),
                     "health": unit.health, "max_health": unit.max_health})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _confirmed(log, sequence, caster, target, cast):
    events = [row for row in log.events if row["sequence"] > sequence and row["source_guid"] == str(caster)
              and row["type"] in ("heal", "damage") and row["spell_id"] in (ALLY_EFFECT, ENEMY_EFFECT)]
    if not events:
        missed = any(row["guid"] == str(target) for row in cast.get("misses", ()))
        return {"status": "missed" if missed else "effect_unconfirmed", "mode": None, "primary": None,
                "splash": [], "healing": combat_log.healing_totals([]), "effective_damage": 0}

    effect = events[0]["spell_id"]
    mode, direct, spread = ("ally", "heal", "damage") if effect == ALLY_EFFECT else ("enemy", "damage", "heal")
    primary = next((row for row in events if row["spell_id"] == effect and row["target_guid"] == str(target)
                    and row["type"] == direct), None)
    splash = [row for row in events if row["spell_id"] == effect and row["target_guid"] != str(target)
              and row["type"] == spread]
    confirmed = ([primary] if primary else []) + splash
    return {"status": "observed" if primary else "partially_observed", "mode": mode, "effect_spell_id": effect,
            "primary": primary, "splash": splash,
            "healing": combat_log.healing_totals([row for row in confirmed if row["type"] == "heal"]),
            "effective_damage": sum(row["effective_amount"] for row in confirmed if row["type"] == "damage")}


def _run(world, token, preview, timeout, faction_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"spell_id": SPELL, "request_sent": False, "preview": preview, "splash_radius_yards": SPLASH_RADIUS,
              "max_splash_targets": MAX_SPLASH_TARGETS}
    me = play.me()
    if (me is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    target = targeting.resolve(world, token)
    unit = play.objs.get(target)
    if unit is None or unit.kind not in ("unit", "player"):
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(target), target_entry=unit.entry, map_id=map_id)
    if not unit.alive():
        return dict(result, status="target_dead")
    position = world.pos if target == caster else unit.position()
    if position is None:
        return dict(result, status="position_unavailable")
    group = group_healing.group_members(world)
    relation = _relation(world, unit, group, me.u32(faction_field), faction_field)
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, me.combat_reach + unit.combat_reach, 0,
                                     {"min": 0, "max": CAST_RANGE}, unit.entry)
    result.update(center=position, target_relation=relation, range=bounds, distance_yards=round(distance, 2))
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if preview:
        result["candidates"] = _candidates(world, unit, position, relation, group, faction_field)
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    log = world.combat_log
    sequence = log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, target, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    # Some recipients' triggered combat logs follow the initial acknowledgement.
    play._wait(lambda: not same_session(), min(1.0, max(0.0, deadline - time.monotonic())), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    return dict(result, **_confirmed(log, sequence, caster, target, cast))


def execute(world, args, positional, options, faction_field):
    if (len(positional) != 1 or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("holy-prism timeout must be finite and positive")
    emit_data(world, "holy_prism", _run(world, positional[0], "preview" in options, timeout, faction_field))
