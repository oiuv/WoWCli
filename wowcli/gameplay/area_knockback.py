"""Preview Typhoon and Thunderstorm and observe PvE displacement."""

import math
import time

from wowcli.gameplay import auras, reactions
from wowcli.session import emit_data


# Build 18414 SpellEffect and SpellRadius: Typhoon triggers 61391 (radius
# index 10 and a 90-degree cone); Thunderstorm uses radius index 13.
TYPHOON = 132469
THUNDERSTORM = 51490
THUNDERSTORM_GLYPH_ID = 612
THUNDERSTORM_GLYPH_AURA = 62132
SPELLS = {"typhoon": (TYPHOON, 61391, 30, 90),
          "thunderstorm": (THUNDERSTORM, THUNDERSTORM, 10, None)}
DEFAULT_TIMEOUT = 5.0


def _preview_targets(units, origin, facing, radius, cone, reaction_view):
    rows = []
    for guid, (unit, position, _) in units.items():
        distance = math.dist(origin, position)
        if not unit.attackable() or distance >= radius + unit.combat_reach:
            continue
        angle = math.atan2(position[1] - origin[1], position[0] - origin[0])
        offset = abs(math.remainder(angle - facing, math.tau))
        if cone is not None and offset > math.radians(cone / 2):
            continue
        reaction = reaction_view.describe(unit)
        if (reaction["attack_restrictions"]
                or all(reaction[direction]["reaction"] == "friendly" for direction in ("toward_you", "from_you"))):
            continue
        rows.append({"guid": guid, "entry": unit.entry, "position": position,
                     "distance_yards": round(distance, 2), "angle_degrees": round(math.degrees(offset), 1),
                     "reaction": reaction["toward_you"]["reaction"]})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _movement(play, origin, unit, before, now):
    spline = unit.last_parabolic_spline
    if spline is None or spline is before:
        status = "movement_unconfirmed" if play.objs.get(unit.guid) is unit else "target_left_view"
        return status, None

    start, destination = spline.pts[0], spline.pts[-1]
    # A subsequent chase or another effect must not be counted as this push.
    away = (start[0] - origin[0], start[1] - origin[1])
    delta = (destination[0] - start[0], destination[1] - start[1])
    if math.hypot(*delta) <= 0.1 or away[0] * delta[0] + away[1] * delta[1] < 0:
        return "movement_unconfirmed", None

    row = {"start": start, "destination": destination, "duration_ms": spline.dur}
    if play.objs.get(unit.guid) is not unit:
        return "movement_started", row
    if unit.spline is spline:
        position = unit.position(now) if now >= spline.end_t() else None
    else:
        position = unit.spline.pts[0] if unit.spline is not None else unit.position(now)
    if position is not None and math.dist(position, destination) <= 1.0:
        return "landed", dict(row, position=position)
    return "movement_started", row


def _run(world, verb, preview, timeout, reaction_fields):
    spell, effect, radius, cone = SPELLS[verb]
    play, caster, map_id = world.play, world.char_guid, world.map_id
    origin, facing = world.pos, world.orientation
    result = {"spell_id": spell, "effect_spell_id": effect, "radius_yards": radius,
              "cone_degrees": cone, "preview": preview, "request_sent": False}

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is not None)

    if (not same_session() or map_id is None or origin is None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    glyph = False
    if spell == THUNDERSTORM:
        layout = play.talent_layout
        if layout is not None and layout.active_group is not None:
            glyph = THUNDERSTORM_GLYPH_ID in layout.groups[layout.active_group].glyph_ids
        else:
            glyph = auras.active_self_aura(world, THUNDERSTORM_GLYPH_AURA) is not None
    result.update(map_id=map_id, origin=origin, facing=facing, glyph_suppressed=glyph)
    units = {str(unit.guid): (unit, position, unit.last_parabolic_spline)
             for unit in play.objs.values() if unit.kind == "unit" and unit.alive()
             and (position := unit.position()) is not None}
    typhoon = spell == TYPHOON
    candidates = []
    if preview or typhoon:
        candidates = _preview_targets(units, origin, facing, radius, cone,
                                      reactions.Reactions(world, reaction_fields))
    if preview:
        result["visible_candidates"] = candidates
    cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                            include_spell_estimates=preview)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    started = time.monotonic()
    deadline = started + timeout
    cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    # The triggered Typhoon effect can omit SpellGo. Its fresh daze aura
    # identifies the caster and target independently of the movement packet.
    misses = {row["guid"]: row for row in cast["misses"]}
    hit_guids = units.keys() & (set(cast["hits"]) | misses.keys())
    candidates = {row["guid"] for row in candidates}
    aura_hits = {}
    rows = {}

    def settled():
        if not same_session():
            return True
        if typhoon:
            for guid in units.keys() - aura_hits.keys():
                slots = play.combat.auras.get(int(guid), {})
                aura = auras.observed_aura(slots, effect, caster)
                if aura is not None and aura[1] >= started:
                    aura_hits[guid] = auras.reported_aura(aura)
        now = time.time()
        for guid in aura_hits if typhoon else hit_guids:
            if rows.get(guid, {}).get("status") == "landed":
                continue
            unit, _, before = units[guid]
            row = {"guid": guid, "entry": unit.entry}
            if guid in aura_hits:
                row["aura"] = aura_hits[guid]
            if guid in misses:
                miss = misses[guid]
                row.update(status="immune" if miss["reason_name"] in ("IMMUNE", "IMMUNE2") else "missed",
                           miss=miss)
            else:
                status, movement = _movement(play, origin, unit, before, now)
                row["status"] = "glyph_suppressed" if glyph and status == "movement_unconfirmed" else status
                if movement is not None:
                    row["movement"] = movement
            rows[guid] = row
        if typhoon and (not candidates <= aura_hits.keys() or (not rows and time.monotonic() - started < 0.25)):
            return False
        return all(row["status"] not in ("movement_unconfirmed", "movement_started") for row in rows.values())

    if not settled():
        play._wait(settled, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    settled()
    empty_status = "effect_unconfirmed" if typhoon and candidates else "no_visible_npc_hits"
    return dict(result, status="resolved" if rows else empty_status,
                target_evidence="caster_aura" if typhoon else "cast_hits",
                targets=sorted(rows.values(), key=lambda row: row["guid"]),
                landed_count=sum(row["status"] == "landed" for row in rows.values()))


def execute(world, verb, args, positional, options, reaction_fields):
    usage = f"usage: {verb} [preview=1] [timeout=SECONDS]"
    if (positional or len(args) != len(options) or options.keys() - {"preview", "timeout"}
            or options.get("preview", "1") != "1"):
        raise ValueError(usage)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(usage)
    emit_data(world, "area_knockback", _run(world, verb, "preview" in options, timeout, reaction_fields))
