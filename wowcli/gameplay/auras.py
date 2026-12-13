"""Filter visible auras and wait for a matching gain or removal."""

import math
import struct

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
