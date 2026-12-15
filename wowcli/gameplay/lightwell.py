"""Place a Holy Priest's Lightwell and confirm use of its healing charges."""

import math
import time

from wowcli.gameplay import auras, casting, combat_log, group_healing, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


AUTO, CLICKABLE = 126135, 724
GLYPH_AURA = 126133
CAST_RANGE = 40.0
CLICK_RANGE = 5.0
DEFAULT_TIMEOUT = 5.0
DEFAULT_WAIT = 7.0
# NPC entry: (mode, charge aura, healing spell).
WELLS = {
    64571: ("automatic", 126150, 126154),
    31897: ("clickable", 59907, 7001),
}
ENTRIES = {AUTO: 64571, CLICKABLE: 31897}
USAGE = (
    "usage: lightwell | lightwell place [at=X,Y,Z|on=TARGET] "
    "[preview=1] [timeout=SECONDS] [wait=SECONDS] | "
    "lightwell click GUID [preview=1] [wait=SECONDS]"
)


def _charges(play, unit):
    observed = auras.observed_aura(play.combat.auras.get(unit.guid, {}), WELLS[unit.entry][1], unit.guid)
    if observed is not None:
        aura = auras.reported_aura(observed)
        if aura["remaining_ms"] != 0:
            return aura["stacks_or_charges"]
    return None


def _visible(world, owner_fields):
    for unit in world.play.objs.values():
        if unit.kind == "unit" and unit.entry in WELLS and unit.alive():
            owner = combat_log.summon_owner(world.combat_log, unit, owner_fields, ENTRIES)
            yield unit, owner


def _describe(world, unit, owner):
    pos = unit.position()
    return {"guid": str(unit.guid), "entry": unit.entry, "owner_guid": str(owner) if owner else None,
            "mode": WELLS[unit.entry][0], "position": pos,
            "distance_yards": round(math.dist(world.pos, pos), 2) if world.pos is not None and pos else None,
            "charges": _charges(world.play, unit)}


def _heals(log, since, owner, effect, recipient=None):
    owner = str(owner)
    return [event for event in log.events
            if event["sequence"] > since and event["type"] == "heal" and event["spell_id"] == effect
            and event["source_guid"] == owner and (recipient is None or event["target_guid"] == recipient)]


def _place(world, result, on, at, preview, timeout, wait, owner_fields, same_session):
    play, caster, log = world.play, world.char_guid, world.combat_log
    spell = next((key for key in ENTRIES if key in play.known_spells), None)
    if spell is None:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    glyph = auras.observed_aura(play.combat.auras.get(caster, {}), GLYPH_AURA, caster)
    fallback = None
    if spell == AUTO and glyph and auras.reported_aura(glyph)["remaining_ms"] != 0:
        fallback = {"spell_id": CLICKABLE, "override_aura_id": GLYPH_AURA}
    override = spell_override(world, spell) or fallback
    effective = override["spell_id"] if override else spell
    if effective not in ENTRIES:
        return dict(result, status="unsupported_spell", spell_id=effective)
    result.update(spell_id=effective, requested_spell_id=spell, mode=WELLS[ENTRIES[effective]][0])

    center = at if at is not None else world.pos
    if on is not None:
        guid = targeting.resolve(world, on)
        anchor = play.objs.get(guid)
        if anchor is None or anchor.kind not in ("unit", "player"):
            return dict(result, status="anchor_not_visible")
        center = world.pos if guid == caster else anchor.position()
        if center is None:
            return dict(result, status="position_unavailable")
        result["anchor_guid"] = str(guid)
    distance = math.dist(world.pos, center)
    result.update(position=center, distance_yards=round(distance, 2), cast_range_yards=CAST_RANGE)
    if distance > CAST_RANGE:
        return dict(result, status="out_of_range")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    before = {unit.guid for unit, _ in _visible(world, owner_fields)}
    since = log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, None, timeout, destination=center, check_cooldown=True,
                           fallback_override=fallback)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    actual = cast["spell_id"]
    if actual not in ENTRIES:
        return dict(result, status="unexpected_spell")
    entry = ENTRIES[actual]
    result.update(spell_id=actual, mode=WELLS[entry][0])
    placed = None

    def arrived():
        nonlocal placed
        if not same_session():
            return True
        placed = next((unit for unit, owner in _visible(world, owner_fields)
                       if unit.entry == entry and owner == caster and unit.guid not in before), None)
        return placed is not None

    play._wait(arrived, max(0., deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if placed is None:
        return dict(result, status="summon_unconfirmed", well=None)
    well = _describe(world, placed, caster)
    if wait:
        play._wait(lambda: not same_session() or play.objs.get(placed.guid) is not placed, wait, step=0.1)
    if not same_session():
        return dict(result, status="session_changed")
    gone = play.objs.get(placed.guid) is not placed
    heals = _heals(log, since, caster, WELLS[entry][2])
    return dict(result, status="placed", well=well, well_gone=gone,
                charges_after=None if gone else _charges(play, placed), heals=heals,
                healing=combat_log.healing_totals(heals))


def _click(world, result, guid, preview, wait, owner_fields, same_session):
    play, caster, log = world.play, world.char_guid, world.combat_log
    match = next(((unit, owner) for unit, owner in _visible(world, owner_fields) if unit.guid == guid), None)
    if match is None:
        return dict(result, status="well_not_visible")
    unit, owner = match
    well = _describe(world, unit, owner)
    result["well"] = well
    if unit.entry != ENTRIES[CLICKABLE]:
        return dict(result, status="automatic_well")
    if not owner:
        return dict(result, status="owner_unconfirmed")
    if owner not in group_healing.group_members(world):
        return dict(result, status="outside_group")
    if well["position"] is None:
        return dict(result, status="position_unavailable")
    bounds = spell_info.range_bounds(math.dist(world.pos, well["position"]), play.me().combat_reach + unit.combat_reach,
                                     0, {"min": 0., "max": CLICK_RANGE}, unit.entry)
    result["range"] = bounds
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if well["charges"] == 0:
        return dict(result, status="no_charges")
    if preview:
        return dict(result, status="ready")

    effect = WELLS[unit.entry][2]
    since = log.sequence
    before = auras.observed_aura(play.combat.auras.get(caster, {}), effect, owner)
    world.check_action_budget()
    world.spellclick(unit.guid)
    result["request_sent"] = True
    applied = None

    def collect():
        nonlocal applied
        if not same_session():
            return True
        current = auras.observed_aura(play.combat.auras.get(caster, {}), effect, owner)
        if applied is None and auras.observed_change(before, current) is not None:
            applied = current
        return False

    play._wait(collect, wait, step=0.1)
    if not same_session():
        return dict(result, status="session_changed")
    heals = []
    if applied is not None:
        applied_ms = int((applied[1] - log.started) * 1000)
        heals = [event for event in _heals(log, since, owner, effect, str(caster))
                 if event["time_ms"] >= applied_ms]
    gone = play.objs.get(unit.guid) is not unit
    status = "healing_observed" if heals else "applied" if applied is not None else "unconfirmed"
    return dict(result, status=status, aura=auras.reported_aura(applied) if applied else None,
                well_gone=gone, charges_after=None if gone else _charges(play, unit),
                heals=heals, healing=combat_log.healing_totals(heals))


def execute(world, args, positional, options, owner_fields):
    action = positional[0] if positional else "state"
    keys = {"state": set(), "place": {"at", "on", "preview", "timeout", "wait"},
            "click": {"preview", "wait"}}
    counts = {"state": 0, "place": 1, "click": 2}
    if (action not in keys or len(positional) != counts[action]
            or len(args) != len(positional) + len(options) or options.keys() - keys[action]
            or {"at", "on"} <= options.keys() or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", DEFAULT_WAIT))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("lightwell requires a finite positive timeout and a finite nonnegative wait")
    guid = int(positional[1]) if action == "click" and positional[1].isdecimal() else 0
    if action == "click" and not 0 < guid < 1 << 64:
        raise ValueError(USAGE)
    at = casting.ground_destination(options["at"]) if "at" in options else None

    play, caster, map_id = world.play, world.char_guid, world.map_id
    preview = "preview" in options
    result = {"action": action, "preview": preview, "request_sent": False}

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    if play.me() is None or map_id is None or not same_session():
        result["status"] = "unavailable"
    elif action == "state":
        wells = [_describe(world, unit, owner) for unit, owner in _visible(world, owner_fields)]
        result.update(status="observed", wells=sorted(wells, key=lambda row: (
            math.inf if row["distance_yards"] is None else row["distance_yards"], row["guid"])))
    elif world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
        result["status"] = "unavailable"
    elif action == "place":
        result = _place(world, result, options.get("on"), at, preview, timeout, wait, owner_fields, same_session)
    else:
        result = _click(world, result, guid, preview, wait, owner_fields, same_session)
    emit_data(world, "lightwell", result)
