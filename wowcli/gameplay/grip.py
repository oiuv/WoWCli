"""Pull PvE targets and observe their server-driven jumps."""

import math
import time
from dataclasses import dataclass

from wowcli.gameplay import spell_info, targeting
from wowcli.gameplay.spell_requirements import facing_requirements
from wowcli.session import emit_data


DEATH_GRIP = 49576
GOREFIENDS_GRASP = 108199
COMMANDS = {"death-grip": DEATH_GRIP, "gorefiends-grasp": GOREFIENDS_GRASP}
DEFAULT_TIMEOUT = 8.0
GRASP_RADIUS = 20.0  # Build 18414 SpellEffect 108199 effect 1, SpellRadius 9.
CAST_RANGE = {"min": 0.0, "max": 30.0}
LANDING_RADIUS = 5.0


@dataclass
class PullTarget:
    unit: object
    start: tuple
    previous_spline: object

    @classmethod
    def snapshot(cls, unit, start):
        return cls(unit, start, unit.last_parabolic_spline)

    def describe(self, center):
        return {"guid": str(self.unit.guid), "entry": self.unit.entry, "position": self.start,
                "distance_to_anchor": round(math.dist(self.start, center), 2)}

    def observe(self, play, center, now):
        unit = self.unit
        if play.objs.get(unit.guid) is not unit:
            return "target_left_view", None
        spline = unit.last_parabolic_spline
        if spline is None or spline is self.previous_spline:
            return "movement_unconfirmed", None
        start, destination = spline.pts[0], spline.pts[-1]
        remaining = math.dist(destination, center)
        if remaining > LANDING_RADIUS or remaining + 0.5 >= math.dist(start, center):
            return "movement_unconfirmed", None

        movement = {"start": start, "destination": destination, "duration_ms": spline.dur}
        current = unit.spline
        position = unit.position(now)
        if current is spline and now >= spline.end_t():
            return "landed", dict(movement, position=position)
        # Chase can replace the jump before the command next regains control.
        # The chase's start (or a server stop position) can corroborate arrival.
        if current is not spline:
            next_position = current.pts[0] if current is not None else position
            if next_position is not None and math.dist(next_position, destination) <= 1.0:
                return "landed", dict(movement, position=next_position)
        return "movement_started", movement


def _targets(play, center_guid, center):
    targets = {}
    for guid, unit in play.objs.items():
        if guid == center_guid or unit.kind != "unit" or not unit.alive():
            continue
        position = unit.position()
        if position is not None:
            targets[str(guid)] = PullTarget.snapshot(unit, position)
    candidates = [target.describe(center) for target in targets.values()
                  if target.unit.attackable() and math.dist(target.start, center) < GRASP_RADIUS + target.unit.combat_reach]
    candidates.sort(key=lambda row: (row["distance_to_anchor"], row["guid"]))
    return targets, candidates


def _result(world, spell, token, preview, timeout):
    play, caster, map_id, origin = world.play, world.char_guid, world.map_id, world.pos
    result = {"spell_id": spell, "preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or origin is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    area = spell == GOREFIENDS_GRASP
    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    target_position = origin if guid == caster else unit.position() if unit is not None else None
    if unit is None or unit.kind not in ("unit", "player") or target_position is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_position=target_position, map_id=map_id)
    if not area and (unit.kind != "unit" or not unit.attackable()):
        return dict(result, status="choose_attackable_npc")
    if not unit.alive():
        return dict(result, status="target_dead")

    if guid != caster:
        bounds = spell_info.range_bounds(math.dist(origin, target_position),
                                         me.combat_reach + unit.combat_reach, 0, CAST_RANGE, unit.entry)
        result["range"] = bounds
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")
        if preview:
            result["facing"] = facing_requirements(world, spell, unit, target_position)
            if result["facing"]["status"] == "unmet":
                return dict(result, status="wrong_facing")
    if cooldown := play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                  include_spell_estimates=preview):
        return dict(result, status="cooldown", cooldown=cooldown)

    center = target_position if area else origin
    if area:
        targets, candidates = _targets(play, guid, center)
        result.update(radius_yards=GRASP_RADIUS, visible_candidates=candidates)
    else:
        targets = {str(guid): PullTarget.snapshot(unit, target_position)}
    result["anchor_position"] = center
    if preview:
        return dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    destination = cast.get("destination") if area else None
    if destination and destination["transport_guid"] == "0":
        center = destination["xyz"]
        result["anchor_position"] = center

    hits = set(cast["hits"])
    misses = {row["guid"]: row for row in cast["misses"]}
    affected = {key: target for key, target in targets.items() if key in hits and key not in misses}
    observations = {}

    def settled():
        if not same_session():
            return True
        now = time.time()
        for key, target in affected.items():
            before = observations.get(key)
            if before is None or before[0] != "landed":
                observations[key] = target.observe(play, center, now)
        return all(status in ("landed", "target_left_view") for status, _ in observations.values())

    if not settled():
        play._wait(settled, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    settled()

    rows = []
    for key, target in targets.items():
        if miss := misses.get(key):
            status = "immune" if miss["reason_name"] in ("IMMUNE", "IMMUNE2") else "missed"
            rows.append(dict(target.describe(center), status=status, miss=miss))
        elif key in observations:
            status, movement = observations[key]
            if status == "movement_unconfirmed" and math.dist(target.start, center) <= 1.0:
                status = "already_at_anchor"
            row = dict(target.describe(center), status=status)
            if movement is not None:
                row["movement"] = movement
            rows.append(row)
    if area:
        return dict(result, status="resolved" if rows else "no_visible_npc_hits", targets=rows,
                    landed_count=sum(row["status"] == "landed" for row in rows))
    return dict(result, status=rows[0]["status"], target=rows[0]) if rows else dict(result, status="target_not_hit")


def execute(world, verb, args, positional, options):
    area = verb == "gorefiends-grasp"
    if (len(positional) > 1 or (not area and not positional) or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        target = "[NAME_OR_GUID|@target|self]" if area else "GUID|@target"
        raise ValueError(f"usage: {verb} {target} [preview=1] [timeout=SECONDS]")
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(f"{verb} timeout must be finite and positive")
    token = positional[0] if positional else "self"
    emit_data(world, "grip_result", _result(world, COMMANDS[verb], token, "preview" in options, timeout))
