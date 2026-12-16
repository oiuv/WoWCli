"""Filter visible auras and wait for a matching gain or removal."""

import math
import struct
import time

from wowcli.gameplay import targeting
from wowcli.session import emit_data


DISPEL_TYPES = ("none", "magic", "curse", "disease", "poison", "stealth", "invisibility",
                "all", "npc_only", "enrage", "zg_ticket", "unused")
USAGE = ("usage: auras [NAME_OR_GUID] [helpful|harmful] [mine] [spell=ID] "
         "[dispel=TYPE] [wait=SECONDS|wait-gone=SECONDS]")


def dispel_type(value):
    kind = value.casefold()
    if kind not in DISPEL_TYPES:
        raise ValueError("unknown dispel type. Use magic, curse, disease, poison or enrage")
    return kind


def _parse(args):
    unit = side = spell = dispel = timeout = None
    mine = gone = False
    for token in args:
        if token in ("helpful", "harmful") and side is None:
            side = token
        elif token == "mine" and not mine:
            mine = True
        elif token.startswith("spell=") and spell is None:
            spell = int(token[6:])
            if not 0 < spell <= 0xFFFFFFFF:
                raise ValueError(USAGE)
        elif token.startswith("dispel=") and dispel is None:
            dispel = dispel_type(token[7:])
        elif token.startswith(("wait=", "wait-gone=")) and timeout is None:
            timeout = float(token.split("=", 1)[1])
            gone = token.startswith("wait-gone=")
            if not math.isfinite(timeout) or timeout <= 0:
                raise ValueError(USAGE)
        elif unit is None and "=" not in token and token not in ("helpful", "harmful", "mine"):
            unit = token
        else:
            raise ValueError(USAGE)
    return unit, side, spell, dispel, mine, timeout, gone


def _metadata(catalog, spell):
    try:
        record = catalog.lookup("spell", spell)
    except (OSError, ValueError, struct.error):
        record = None
    try:
        kind = catalog.spell_dispel_type(spell) if record else None
    except (OSError, ValueError, struct.error):
        kind = None
    dispel = DISPEL_TYPES[kind] if kind is not None and 0 <= kind < len(DISPEL_TYPES) else None
    return record["name"] if record else None, dispel


def movement_impairments(combat, guid, effect_masks):
    state = combat.snapshot(guid)
    active = [aura for aura in state["auras"] if aura["remaining_ms"] != 0]
    return {(aura["spell_id"], aura["caster_guid"], aura["slot"]): aura for aura in active
            if aura["flags"] & 0x10 and (
                aura["effect_mask"] & effect_masks.get(aura["spell_id"], 0)
                or any(effect["mechanic"] in ("root", "snare") for effect in aura.get("control_effects", ()))
            )}, state["aura_baseline_received"]


def observed_aura(slots, spell, caster):
    return next(((slot, stamp, aura) for slot, (stamp, aura) in slots.items()
                 if aura["spell_id"] == spell and aura["caster_guid"] == str(caster)), None)


def reported_aura(observed):
    slot, stamp, data = observed
    remaining = data["remaining_ms"]
    if remaining is not None:
        remaining = max(0, remaining - int((time.monotonic() - stamp) * 1000))
    return dict(data, slot=slot, remaining_ms=remaining)


def active_self_aura(world, spell):
    caster = world.char_guid
    observed = observed_aura(world.play.combat.auras.get(caster, {}), spell, caster)
    if observed is not None and reported_aura(observed)["remaining_ms"] != 0:
        return observed
    return None


def observed_change(before, current):
    if current is None:
        return None
    if before is None:
        return "applied"
    slot, stamp, aura = current
    old_slot, old_stamp, old = before
    if stamp == old_stamp and slot == old_slot:
        return None
    if aura["stacks_or_charges"] > old["stacks_or_charges"]:
        return "stacked"
    if slot != old_slot:
        return "refreshed"
    duration, old_duration = aura["remaining_ms"], old["remaining_ms"]
    if duration is not None and old_duration is not None:
        # Compare expiration timestamps to disregard ordinary countdown updates.
        if stamp + duration / 1000 > old_stamp + old_duration / 1000 + 0.1:
            return "refreshed"
    return None


def matching(world, guid, metadata, *, side=None, spell=None, dispel=None, mine=False):
    """Filter one visible unit, reusing static spell data across a scan or wait."""
    state = world.play.combat.snapshot(guid)
    rows = []
    missing = 0
    for row in state["auras"]:
        key = row["spell_id"]
        if spell and spell != key:
            continue
        own = row["caster_guid"] == str(world.char_guid)
        flags = row["flags"]
        effect = "harmful" if flags & 0x10 else "helpful" if flags & 0x02 else "unknown"
        if (mine and not own) or (side and side != effect):
            continue
        if key not in metadata:
            metadata[key] = _metadata(world.client_catalog, key)
        name, kind = metadata[key]
        if dispel and kind is None:
            missing += 1
        if dispel and kind != dispel:
            continue
        rows.append(dict(row, name=name, kind=effect, mine=own, dispel=kind))
    baseline = state["aura_baseline_received"]
    return rows, baseline, missing


def filter_unit(world, guid, metadata, spell, without):
    """A missing spell is conclusive only after a full list for this unit."""
    rows, baseline, _ = matching(world, guid, metadata, spell=spell)
    if not rows and not baseline:
        return None, rows, baseline
    return bool(rows) != without, rows, baseline


def snapshot(world, args):
    token, side, spell, dispel, mine, timeout, gone = _parse(args)
    unit = targeting.visible_unit(world, token)
    guid = unit.guid
    metadata = {}
    seen = False

    def current():
        nonlocal seen
        if world.play.objs.get(guid) is not unit:
            return {"status": "left_view", "guid": str(guid), "auras": []}
        rows, baseline, missing = matching(world, guid, metadata, side=side, spell=spell, dispel=dispel, mine=mine)
        if rows:
            status = "observed"
            seen = True
        elif missing:
            status = "data_unavailable"
        elif baseline or seen:
            status = "absent"
        else:
            status = "not_observed"
        return {"status": status, "guid": str(guid), "baseline_received": baseline,
                "unknown_dispel_count": missing, "auras": rows}

    if not timeout:
        return current()

    expected = "absent" if gone else "observed"
    done = {expected, "left_view", "data_unavailable"}
    world.play._wait(lambda: current()["status"] in done, timeout, step=0.05)
    result = current()
    if result["status"] not in done:
        result["status"] = "timed_out"
    return result


def execute(world, args):
    emit_data(world, "auras", snapshot(world, args))
