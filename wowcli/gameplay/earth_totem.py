"""Track Earthbind and Earthgrab effects from the player's own earth totem."""

import math

from wowcli.gameplay import totems
from wowcli.session import emit_data


EARTH_SLOT = 2
EARTHBIND = 2484
EARTHGRAB = 51485
RADIUS = 10.0
DEFAULT_WAIT = 5.0
USAGE = "usage: earth-totem [place [preview=1] [timeout=SECONDS] [wait=SECONDS]]"
EFFECTS = {
    EARTHBIND: {3600: "slow"},
    EARTHGRAB: {64695: "root", 116946: "root_lockout", 116947: "slow"},
}


def _effects(play, totem):
    types = EFFECTS[totem["spell_id"]]
    for guid, unit in play.objs.items():
        if unit.kind != "unit" or not unit.alive():
            continue
        auras = {types[aura["spell_id"]]: aura for aura in play.combat.snapshot(guid)["auras"]
                 if aura["caster_guid"] == totem["guid"] and aura["spell_id"] in types
                 and aura["remaining_ms"] != 0}
        if auras:
            yield {"guid": str(guid), "entry": unit.entry, "auras": auras}


def _state(world):
    totem_book = world.play.totems
    last = totem_book.last_created.get(EARTH_SLOT)
    if last is None or last[1]["spell_id"] not in EFFECTS:
        return {"status": "observed", "totem": None, "last_control_guid": None, "targets": []}
    active = totem_book.describe(world, EARTH_SLOT) if totem_book.slots.get(EARTH_SLOT) is last else None
    return {"status": "observed", "totem": active, "last_control_guid": last[1]["guid"],
            "targets": list(_effects(world.play, last[1]))}


def _place(world, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = play.totems.place(world, EARTHBIND, preview, timeout, 0)
    if result["status"] != "placed":
        return result
    totem = result["totem"]
    if totem["spell_id"] not in EFFECTS:
        return result
    expected = {"root", "slow"} if totem["spell_id"] == EARTHGRAB else {"slow"}
    targets = {}

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    def observed():
        if not same_session():
            return True
        for row in _effects(play, totem):
            saved = targets.setdefault(row["guid"], dict(row, auras={}))
            saved["auras"].update(row["auras"])
        slot = play.totems.slots.get(EARTH_SLOT)
        return (slot is None or slot[1]["guid"] != totem["guid"]
                or any(expected <= row["auras"].keys() for row in targets.values()))

    play._wait(observed, wait, step=0.15)
    if not same_session():
        return dict(result, status="session_changed")
    current = play.totems.slots.get(EARTH_SLOT)
    active = current is not None and current[1]["guid"] == totem["guid"]
    if active:
        totem = play.totems.describe(world, EARTH_SLOT)
    received = list(targets.values())
    return dict(result, totem=totem, slot_current=active, targets=received,
                effect_status="observed" if received else "not_observed")


def execute(world, args, positional, options):
    if (positional not in ([], ["place"]) or (not positional and options)
            or len(args) != len(positional) + len(options) or set(options) - {"preview", "timeout", "wait"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", totems.DEFAULT_TIMEOUT))
    wait = float(options.get("wait", DEFAULT_WAIT))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("earth-totem timeout must be positive and wait must be nonnegative")
    action = positional[0] if positional else "state"
    preview = "preview" in options
    data = _place(world, preview, timeout, wait) if action == "place" else _state(world)
    emit_data(world, "earth_totem", {"action": action, "radius_yards": RADIUS, **data})
