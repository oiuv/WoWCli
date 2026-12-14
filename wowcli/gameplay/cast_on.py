"""Approach one spawn and confirm the player's directed spell on build 18414."""

import math
from dataclasses import dataclass

from wowcli.gameplay import auras, npc_approach, vehicles
from wowcli.gameplay.transport_deck import interaction_distance
from wowcli.session import ActionDeadlineExceeded, emit_data


@dataclass(frozen=True)
class Request:
    spell: int
    entry: int
    kind: str
    guid: int | None
    minimum: float
    radius: float
    wait: float
    fresh: bool
    aura: int | None
    without: bool


def parse(args, pos, opts):
    allowed = {"guid", "aura", "without-aura", "range", "min", "go", "fresh", "timeout", "stuck", "wait",
               "quest", "near", "within", "onlyif", "deaths", "careful", "crowd", "dry"}
    if len(pos) != 2 or len(args) != len(pos) + len(opts) or opts.keys() - allowed:
        raise ValueError("usage: cast-on SPELL_ID ENTRY [guid=GUID] [range=R] [min=M] [go=1]")
    spell, entry = map(int, pos)
    if not 0 < spell < 1 << 32 or not 0 < entry < 1 << 32:
        raise ValueError("expected a positive spell ID and target entry")
    if any(opts.get(key, "0") not in ("0", "1") for key in ("go", "fresh")):
        raise ValueError("expected go=0|1 and fresh=0|1")
    kind = "go" if opts.get("go") == "1" else "unit"
    minimum, radius = float(opts.get("min", 0)), float(opts.get("range", 20))
    wait = float(opts.get("wait", 8))
    if not 0 <= minimum < radius or not math.isfinite(radius) or not math.isfinite(wait) or wait < 0:
        raise ValueError("expected finite 0 <= min < range and wait >= 0")
    guid = npc_approach.exact_guid(args, opts)
    without = "without-aura" in opts
    aura = opts.get("without-aura" if without else "aura")
    if aura is not None:
        if kind != "unit" or (without and "aura" in opts) or not 0 < int(aura) < 1 << 32:
            raise ValueError("choose one positive aura=ID or without-aura=ID for a unit")
        aura = int(aura)
    return Request(spell, entry, kind, guid, minimum, radius, wait, opts.get("fresh") == "1", aura, without)


def _choose(world, request, args, radius, guid, eligible, timeout, stuck, quest):
    play = world.play
    kinds = (request.kind,)
    if world.pos is not None:
        # Prefer a target already in the requested window, especially for Charge.
        choices = [obj for obj in play.objects_of(request.entry, kinds)
                   if (guid is None or obj.guid == guid)
                   and request.minimum <= interaction_distance(world, obj) <= radius and eligible(obj)]
        if choices:
            return min(choices, key=lambda obj: interaction_distance(world, obj))
    return play.goto_object("cast-on", args, request.entry, kinds, radius, timeout, stuck, quest=quest,
                            pred=eligible, target_guid=guid)


def _cast(world, request, target):
    play = world.play
    bar = play.control_bar if play.vehicle else None
    try:
        with world.action_budget(request.wait):
            if bar and bar.owner == play.vehicle_guid:
                for slot, (spell, _) in enumerate(bar.buttons, 1):
                    if spell == request.spell:
                        return vehicles.cast(world, spell, slot, play.vehicle_guid, target, destination=None,
                                             elevation=None, speed=None, timeout=request.wait)
            return world.casts.run(world, request.spell, target, request.wait)
    except ActionDeadlineExceeded:
        # pump() checks the deadline again after dispatching packets. A matching
        # reply from this request can already be available in that final batch.
        if world.casts.result is not None:
            return world.casts.result
        # The request has gone out. Repeating an unconfirmed spell could spend resources twice.
        return {"spell_id": request.spell, "status": "timed_out", "cast_sequence": world.casts.sequence}


def _step_back(world, position, minimum, args, stuck):
    dx, dy = world.pos[0] - position[0], world.pos[1] - position[1]
    angle = math.atan2(dy, dx)
    distance = max(minimum, 5) + 3
    spot = (position[0] + math.cos(angle) * distance, position[1] + math.sin(angle) * distance, world.pos[2])
    world.play.walk_to(lambda: spot, 1.0, "cast-on", args, timeout=60, stuck_s=stuck, fail="return")
    return distance + 1


def execute(world, args, request, timeout, stuck, quest):
    play = world.play
    used = play.used_targets.setdefault(("cast-on", request.spell, request.entry), set()) if request.fresh else ()
    metadata = {}

    def eligible(obj):
        if obj.guid in used or (obj.kind == "unit" and not obj.alive()):
            return False
        if request.aura is not None:
            return auras.filter_unit(world, obj.guid, metadata, request.aura, request.without)[0] is True
        return True

    guid, radius = request.guid, request.radius
    result = {"spell_id": request.spell, "entry": request.entry, "kind": request.kind,
              "requested_guid": str(guid) if guid else None, "attempts": []}
    if request.aura:
        result["aura_filter"] = {"spell_id": request.aura, "without": request.without}
    for attempt in range(5):
        obj = _choose(world, request, args, radius, guid, eligible, timeout, stuck, quest)
        if obj is not None and guid is None:
            guid = obj.guid
        result["guid"] = str(guid) if guid else None
        if (obj is None or play.objs.get(guid) is not obj or not obj.position() or obj.kind != request.kind
                or obj.entry != request.entry or not eligible(obj)):
            result.update(status="target_changed", sent=bool(result["attempts"]))
            emit_data(world, "cast_on_result", result)
            play.stuck("cast-on", args, f"target-changed entry={request.entry} guid={guid}", quest)
        play.face(obj.position())
        world.check_action_budget()
        world.set_selection(guid)
        distance = interaction_distance(world, obj)
        cast = _cast(world, request, guid)
        result["attempts"].append({"distance": round(distance, 3), "status": cast["status"],
                                   "cast_sequence": cast["cast_sequence"], "reason_name": cast.get("reason_name")})
        if cast["status"] != "rejected" or attempt == 4:
            break
        reason = cast["reason_name"]
        if reason in ("LINE_OF_SIGHT", "OUT_OF_RANGE"):
            radius = max(request.minimum + 1, radius / 2)
        elif reason == "UNIT_NOT_INFRONT":
            x, y, _ = obj.position()
            world.move_face(math.atan2(y - world.pos[1], x - world.pos[0]) % math.tau)
        elif reason == "TOO_CLOSE":
            radius = _step_back(world, obj.position(), request.minimum, args, stuck)
        else:
            break

    result.update(status=cast["status"], sent=True, cast=cast)
    emit_data(world, "cast_on_result", result)
    if cast["status"] == "rejected":
        play.stuck("cast-on", args, "cast-failed result=%d(%s)" % (cast["reason"], cast["reason_name"]), quest)
    if request.fresh and cast["status"] == "executed":
        used.add(guid)
    play.ok("cast-on", args, f"target={guid} status={cast['status']} quest={play.quest_state_str(quest)}")
