"""Place Windwalk Totem and observe movement protection for the active group."""

import math
import struct
import time

from wowcli.gameplay import group_healing, totems
from wowcli.session import emit_data


SPELL = 108273
PROTECTION = 114896
AIR_SLOT = 4
RADIUS_YARDS = 40.0
DEFAULT_WAIT = 2.0
USAGE = "usage: windwalk-totem [place [preview=1] [timeout=SECONDS] [wait=SECONDS]]"


def _members(world, members, source, center, movement_effects):
    for guid, member in members.items():
        unit = world.play.objs.get(guid)
        alive = unit is not None and unit.kind == "player" and unit.alive()
        visible = unit is not None and unit.kind == "player"
        pos = unit.position() if visible else None
        distance = round(math.dist(center, pos), 2) if center is not None and pos is not None else None
        snapshot = world.play.combat.snapshot(guid) if visible else None
        active = [aura for aura in snapshot["auras"] if aura["remaining_ms"] != 0] if snapshot else []
        protection = next((aura for aura in active
                           if aura["spell_id"] == PROTECTION and aura["caster_guid"] == source), None)
        impairments = [aura for aura in active if aura["flags"] & 0x10 and (
            aura["effect_mask"] & movement_effects.get(aura["spell_id"], 0)
            or any(effect["mechanic"] in ("root", "snare") for effect in aura.get("control_effects", ()))
        )]
        yield {"guid": str(guid), "name": member["name"], "online": member["online"], "visible": visible,
               "alive": alive if visible else None, "distance_yards": distance, "protection": protection,
               "movement_impairments": impairments,
               "aura_baseline_received": bool(snapshot and snapshot["aura_baseline_received"])}


def _totem(world):
    play = world.play
    latest = play.totems.last_by_spell.get(SPELL)
    current = play.totems.slots.get(AIR_SLOT)
    if latest is current and latest is not None:
        return play.totems.describe(world, AIR_SLOT)
    if latest is not None:
        row = latest[1]
        unit = play.objs.get(int(row["guid"]))
        if unit is not None and unit.alive():
            return dict(row, visible=True, entry=unit.entry, position=unit.position(), element="air")
    return None


def _lost(before, after, elapsed_now_ms):
    if not after["visible"] or not after["aura_baseline_received"]:
        return []
    current = {(aura["spell_id"], aura["caster_guid"], aura["slot"]) for aura in after["movement_impairments"]}
    return [aura for aura in before["movement_impairments"]
            if (aura["spell_id"], aura["caster_guid"], aura["slot"]) not in current
            and (aura["remaining_ms"] is None or aura["remaining_ms"] > elapsed_now_ms)]


def _run(world, place, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return {"status": "unavailable", "request_sent": False}

    try:
        movement_effects = world.client_catalog.movement_impairing_auras
        data_available = True
    except (OSError, ValueError, struct.error):
        movement_effects, data_available = {}, False
    members = group_healing.group_members(world)
    latest = play.totems.last_by_spell.get(SPELL)
    last_guid = latest[1]["guid"] if latest is not None else None
    totem = _totem(world)
    center = world.pos if place else totem.get("position") if totem else None
    rows = list(_members(world, members, last_guid, center, movement_effects))
    base = {"radius_yards": RADIUS_YARDS, "movement_spell_data_available": data_available,
            "last_totem_guid": last_guid, "members": rows, "totem": totem,
            "slot_current": bool(totem and play.totems.slots.get(AIR_SLOT) is latest)}

    if not place:
        return dict(base, status="observed", request_sent=False)

    preview_recipients = group_healing.preview_candidates(world, members, world.pos, RADIUS_YARDS)
    base["candidate_guids"] = [row["guid"] for row in preview_recipients]
    started = time.monotonic()
    result = play.totems.place(world, SPELL, preview, timeout, 0)
    if result["status"] != "placed":
        return {**base, **result}

    placement = result["totem"]
    guid = placement["guid"]
    center = placement.get("position")
    if center is None:
        center = result["cast"].get("destination", {}).get("xyz")
    before = {row["guid"]: row for row in rows}
    protected, removals = {}, {}

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    def collect():
        if not same_session():
            return True
        elapsed_ms = (time.monotonic() - started) * 1000
        for row in _members(world, members, guid, center, movement_effects):
            member = row["guid"]
            if row["protection"] is not None:
                protected[member] = row["protection"]
                if member not in removals:
                    removed = _lost(before[member], row, elapsed_ms)
                    if removed:
                        removals[member] = removed
        return False

    immune_events = []

    def observe_immune(cast):
        if cast["spell_id"] not in movement_effects or not same_session():
            return
        for miss in cast["misses"]:
            member = miss["guid"]
            if miss["reason_name"] != "IMMUNE" or member not in before:
                continue
            active = play.combat.snapshot(int(member))["auras"]
            if any(aura["spell_id"] == PROTECTION and aura["caster_guid"] == guid
                   and aura["remaining_ms"] != 0 for aura in active):
                immune_events.append({"spell_id": cast["spell_id"], "source_guid": cast["caster_guid"],
                                      "target_guid": member, "reason": "IMMUNE",
                                      "server_time_ms": cast["server_time_ms"]})

    if wait:
        play.windwalk_spell_observer = observe_immune
        try:
            play._wait(collect, wait, step=0.10)
        finally:
            play.windwalk_spell_observer = None
    collect()
    if not same_session():
        return dict(result, status="session_changed")

    rows = list(_members(world, members, guid, center, movement_effects))
    for row in rows:
        member = row["guid"]
        row["protection_observed"] = protected.get(member)
        row["removed_movement_impairments"] = removals.get(member, [])
    active = _totem(world)
    current = play.totems.slots.get(AIR_SLOT)
    return {**base, **result, "placement": placement, "totem": active, "last_totem_guid": guid, "members": rows,
            "slot_current": bool(current and current[1]["guid"] == guid),
            "effect_status": "observed" if protected else "not_observed", "immune_events": immune_events}


def execute(world, args, positional, options):
    if (positional not in ([], ["place"]) or (not positional and options)
            or len(args) != len(positional) + len(options) or set(options) - {"preview", "timeout", "wait"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", totems.DEFAULT_TIMEOUT))
    wait = float(options.get("wait", DEFAULT_WAIT))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("windwalk-totem timeout must be positive and wait must be nonnegative")
    result = _run(world, bool(positional), "preview" in options, timeout, wait)
    emit_data(world, "windwalk_totem", {"action": "place" if positional else "state", **result})
