"""Place a Rogue's Distract and confirm creature facing from realm movement."""

import math
import time

from wowcli.gameplay import auras, casting, reactions
from wowcli.session import emit_data


SPELL = 1725
STEALTH = 1784
RADIUS = 10.0
BASE_RANGE = 30.0
DEFAULT_TIMEOUT = 4.0
USAGE = "usage: distract at=X,Y,Z [preview=1] [timeout=SECONDS]"


def _candidates(units, center, reaction_view, combat_flag):
    rows = []
    for guid, (unit, position, _) in units.items():
        distance = math.dist(center, position)
        if distance >= RADIUS + unit.combat_reach or not unit.attackable():
            continue
        reaction = reaction_view.describe(unit)
        if (reaction["attack_restrictions"]
                or all(reaction[key]["reaction"] == "friendly" for key in ("toward_you", "from_you"))):
            continue
        rows.append({"guid": guid, "entry": unit.entry, "position": position,
                     "distance_yards": round(distance, 2), "in_combat": bool(unit.unit_flags & combat_flag)})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _turn(unit, previous, center):
    spline = unit.spline
    if (spline is None or spline is previous or spline.facing is None
            or math.dist(spline.pts[0], spline.pts[-1]) > 0.1):
        return None
    x, y, _ = spline.pts[-1]
    heading = spline.heading_at(spline.end_t(), unit.o)
    expected = math.atan2(center[1] - y, center[0] - x)
    if abs(math.remainder(heading - expected, math.tau)) > math.radians(5):
        return None
    return {"position": spline.pts[-1], "facing": heading}


def _stealth(world):
    if auras.active_self_aura(world, STEALTH) is not None:
        return True
    return False if world.char_guid in world.play.combat.complete_auras else None


def _run(world, center, preview, timeout, reaction_fields, combat_flag):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"spell_id": SPELL, "center": center, "preview": preview, "request_sent": False}

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is not None)

    if (not same_session() or map_id is None or world.pos is None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    distance = math.dist(world.pos, center)
    result.update(map_id=map_id, radius_yards=RADIUS, base_range_yards=BASE_RANGE,
                  distance_yards=round(distance, 2), within_base_range=distance <= BASE_RANGE,
                  stealth_before=_stealth(world))
    units = {str(unit.guid): (unit, position, unit.spline) for unit in play.objs.values()
             if unit.kind == "unit" and unit.alive() and (position := unit.position()) is not None}
    if preview:
        result["visible_candidates"] = _candidates(
            units, center, reactions.Reactions(world, reaction_fields), combat_flag)
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        if cooldown:
            return dict(result, status="cooldown", cooldown=cooldown)
        return dict(result, status="ready" if result["within_base_range"] else "outside_base_range")

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, None, timeout, destination=center, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    destination = cast.get("destination")
    if destination and destination["transport_guid"] == "0":
        center = destination["xyz"]
        result["cast_center"] = center
    hits = units.keys() & set(cast["hits"])
    misses = {row["guid"]: row for row in cast["misses"] if row["guid"] in units}
    turns = {}
    terminal = set()

    def observed():
        if not same_session():
            return True
        for guid in hits - terminal - turns.keys():
            unit, _, before = units[guid]
            if turn := _turn(unit, before, center):
                turns[guid] = turn
            elif play.objs.get(unit.guid) is not unit or unit.unit_flags & combat_flag:
                terminal.add(guid)
        return hits <= turns.keys() | terminal

    if not observed():
        play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    observed()
    rows = []
    for guid in sorted(hits | misses.keys()):
        unit, _, _ = units[guid]
        row = {"guid": guid, "entry": unit.entry}
        if miss := misses.get(guid):
            row.update(status="immune" if miss["reason_name"] in ("IMMUNE", "IMMUNE2") else "missed",
                       miss=miss)
        elif guid in turns:
            row.update(status="turned", **turns[guid])
        elif play.objs.get(unit.guid) is not unit:
            row["status"] = "target_left_view"
        elif unit.unit_flags & combat_flag:
            row["status"] = "in_combat"
        else:
            row["status"] = "turn_unconfirmed"
        rows.append(row)
    return dict(result, status="resolved" if rows else "no_visible_npc_hits", targets=rows,
                turned_count=len(turns), stealth_after=_stealth(world))


def execute(world, args, positional, options, reaction_fields, combat_flag):
    if (positional or len(args) != len(options) or "at" not in options
            or options.keys() - {"at", "preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(USAGE)
    center = casting.ground_destination(options["at"])
    emit_data(world, "distract_result",
              _run(world, center, "preview" in options, timeout, reaction_fields, combat_flag))
