"""Place Tremor Totem and confirm its fear, charm and sleep dispels."""

import math
import struct
import time

from wowcli.gameplay import group_healing, totems
from wowcli.session import emit_data


SPELL = 8143
EARTH_SLOT = 2
RADIUS_YARDS = 30.0
DEFAULT_WAIT = 2.0
USAGE = "usage: tremor-totem [place [preview=1] [timeout=SECONDS] [wait=SECONDS]]"


def _member_rows(world, members, center, removable):
    for guid, member in members.items():
        unit = world.play.objs.get(guid)
        visible = unit is not None and unit.kind == "player"
        position = world.pos if guid == world.char_guid else unit.position() if visible else None
        distance = math.dist(center, position) if center is not None and position is not None else None
        snapshot = world.play.combat.snapshot(guid) if visible else None
        active = snapshot["auras"] if snapshot else ()
        controls = [dict(aura, mechanics=removable[aura["spell_id"]]) for aura in active
                    if aura["flags"] & 0x10 and aura["remaining_ms"] != 0 and aura["spell_id"] in removable]
        yield {"guid": str(guid), "name": member["name"], "online": member["online"], "visible": visible,
               "distance_yards": round(distance, 2) if distance is not None else None, "controls": controls,
               "aura_baseline_received": bool(snapshot and snapshot["aura_baseline_received"])}


def _aura_key(aura):
    return aura["spell_id"], aura["caster_guid"], aura["slot"]


def _active_totem(world):
    book = world.play.totems
    current = book.slots.get(EARTH_SLOT)
    if current is not None and current[1]["spell_id"] == SPELL:
        return book.describe(world, EARTH_SLOT)
    return None


def _run(world, place, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return {"status": "unavailable", "request_sent": False}

    try:
        removable = world.client_catalog.tremor_removable_auras
        data_available = True
    except (OSError, ValueError, struct.error):
        removable, data_available = {}, False
    members = group_healing.group_members(world)
    active = _active_totem(world)
    last = play.totems.last_by_spell.get(SPELL)
    center = world.pos if place else active.get("position") if active else None
    rows = list(_member_rows(world, members, center, removable))
    base = {"radius_yards": RADIUS_YARDS, "control_spell_data_available": data_available,
            "totem": active, "last_totem_guid": last[1]["guid"] if last else None, "members": rows}
    if not place:
        return dict(base, status="observed", request_sent=False)

    candidates = group_healing.preview_candidates(world, members, center, RADIUS_YARDS)
    base["candidate_guids"] = [row["guid"] for row in candidates]
    started = time.monotonic()
    before = {row["guid"]: row["controls"] for row in rows}
    result = play.totems.place(world, SPELL, preview, timeout, 0)
    if result["status"] != "placed":
        return {**base, **result}

    placement = result["totem"]
    source = placement["guid"]
    center = placement.get("position") or result["cast"].get("destination", {}).get("xyz")
    removed = {}

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    def collect():
        if not same_session():
            return True
        elapsed_ms = (time.monotonic() - started) * 1000
        current = _member_rows(world, members, center, removable)
        for row in current:
            guid, distance = row["guid"], row["distance_yards"]
            if not row["aura_baseline_received"] or distance is None or distance > RADIUS_YARDS:
                continue
            active = {_aura_key(aura) for aura in row["controls"]}
            for aura in before[guid]:
                key = _aura_key(aura)
                remaining = aura["remaining_ms"]
                if key not in active and (remaining is None or remaining > elapsed_ms):
                    removed.setdefault(guid, {})[key] = aura
        return False

    if wait and any(before.values()):
        play._wait(collect, wait, step=0.10)
    collect()
    if not same_session():
        return dict(result, status="session_changed")

    rows = list(_member_rows(world, members, center, removable))
    for row in rows:
        row["removed_controls"] = list(removed.get(row["guid"], {}).values())
    active = _active_totem(world)
    return {**base, **result, "placement": placement, "totem": active, "last_totem_guid": source, "members": rows,
            "slot_current": bool(active and active["guid"] == source),
            "effect_status": "observed" if removed else "not_observed",
            "effect_evidence": "aura_removed_after_placement" if removed else None}


def execute(world, args, positional, options):
    if (positional not in ([], ["place"]) or (not positional and options)
            or len(args) != len(positional) + len(options) or set(options) - {"preview", "timeout", "wait"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", totems.DEFAULT_TIMEOUT))
    wait = float(options.get("wait", DEFAULT_WAIT))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("tremor-totem timeout must be positive and wait must be nonnegative")
    result = _run(world, bool(positional), "preview" in options, timeout, wait)
    emit_data(world, "tremor_totem", {"action": "place" if positional else "state", **result})
