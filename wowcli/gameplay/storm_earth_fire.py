"""Send, inspect, and recall Windwalker elemental spirits."""

import math
import time
from typing import NamedTuple

from wowcli.gameplay import aura_cancel, auras, combat_log, reactions, spell_info, targeting
from wowcli.packet import BitWriter
from wowcli.session import emit_data


SPELL, FIXATE = 137639, 138130
SPIRITS = {69680: ("storm", 138122), 69792: ("earth", 138121), 69791: ("fire", 138123)}
SUMMON_SPELLS = frozenset(spell for _, spell in SPIRITS.values())
MAX_SPIRITS = 2
DEFAULT_TIMEOUT = 6.0
USAGE = ("usage: storm-earth-fire status | storm-earth-fire send TARGET|@target [preview=1] [timeout=SECONDS] | "
         "storm-earth-fire recall TARGET|@target|all [preview=1] [timeout=SECONDS]")


class Fields(NamedTuple):
    target: int
    summoned_by: int
    created_by: int


def _state(world, fields):
    play, caster = world.play, world.char_guid
    owned = {}
    for unit in play.objs.values():
        if unit.kind == "unit" and unit.entry in SPIRITS and unit.alive():
            owner = combat_log.summon_owner(world.combat_log, unit, (fields.summoned_by, fields.created_by), SUMMON_SPELLS)
            if owner == caster:
                owned[unit.guid] = unit

    fixates = {}
    for target, slots in play.combat.auras.items():
        for _, aura in slots.values():
            if aura["spell_id"] == FIXATE and aura["effect_mask"] & 1:
                fixates[aura["caster_guid"]] = str(target)

    active = auras.active_self_aura(world, SPELL)
    aura = auras.reported_aura(active) if active is not None else None
    if aura is not None:
        count = aura["stacks_or_charges"]
    else:
        count = 0 if caster in play.combat.complete_auras else None
    damage_share = (100, 70, 55)[count] if count in (0, 1, 2) else None
    observed_share = None
    if aura is not None and aura["effect_mask"] & 2 and len(aura["effect_amounts"]) > 1:
        observed_share = 100 + aura["effect_amounts"][1]
    spirits = []
    for unit in owned.values():
        target = unit.u64(fields.target)
        spirits.append({"guid": str(unit.guid), "entry": unit.entry, "element": SPIRITS[unit.entry][0],
                        "target_guid": fixates.get(str(unit.guid)),
                        "current_target_guid": str(target) if target else None})
    return {
        "aura": aura,
        "spirit_count": count,
        "expected_damage_share_pct": damage_share,
        "observed_damage_share_pct": observed_share,
        "spirits": spirits,
    }


def _inspect(world, fields):
    state = _state(world, fields)
    spirit_guids = {row["guid"] for row in state["spirits"]}
    recent = [event for event in world.combat_log.events
              if event["type"] == "damage" and event["source_guid"] in spirit_guids][-15:]
    count = state["spirit_count"]
    status = "active" if count or spirit_guids else "inactive" if count == 0 else "unconfirmed"
    return dict(state, status=status, recent_spirit_damage=recent)


def _recall_all(world, fields, result, before, preview, timeout, same_context):
    aura = before["aura"]
    if aura is None:
        status = "inactive" if before["spirit_count"] == 0 and not before["spirits"] else "aura_unconfirmed"
        return dict(result, status=status)
    if not aura["flags"] & aura_cancel.POSITIVE:
        return dict(result, status="aura_unconfirmed")
    if preview:
        return dict(result, status="ready")
    packet = aura_cancel.encode_request(BitWriter, world.char_guid, SPELL)
    world.send_packet(aura_cancel.CANCEL_AURA, packet)
    play = world.play
    after = before

    def recalled():
        nonlocal after
        if not same_context():
            return True
        after = _state(world, fields)
        return after["spirit_count"] == 0 and not after["spirits"]

    seen = play._wait(recalled, timeout, step=0.1)
    if not same_context():
        return dict(result, status="session_changed", request_sent=True)
    return dict(result, status="recalled_all" if seen else "recall_unconfirmed", request_sent=True, after=after)


def _targeted(world, fields, reaction_fields, operation, token, preview, timeout, before, result, same_context):
    play, caster = world.play, world.char_guid
    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=unit.entry)
    if guid == caster or unit.kind not in ("unit", "player") or not unit.attackable() or not unit.alive():
        return dict(result, status="invalid_target")
    if reactions.Reactions(world, reaction_fields).describe(unit)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")

    active = before["spirits"]
    linked = next((spirit for spirit in active if spirit["target_guid"] == str(guid)), None)
    count = before["spirit_count"]
    if count is None or count != len(active) or any(spirit["target_guid"] is None for spirit in active):
        return dict(result, status="assignments_unconfirmed")
    if any(row["current_target_guid"] not in (None, row["target_guid"]) for row in active):
        return dict(result, status="assignments_conflict")
    if operation == "send" and (linked is not None or count >= MAX_SPIRITS):
        return dict(result, status="already_assigned" if linked is not None else "at_cap")
    if operation == "recall" and linked is None:
        return dict(result, status="target_not_assigned")

    position = unit.position()
    if position is None:
        return dict(result, status="position_unavailable")
    reach = play.me().combat_reach + unit.combat_reach
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, reach, 0, {"min": 0.0, "max": 40.0}, unit.entry)
    result.update(range=bounds, distance_yards=round(distance, 2))
    if preview:
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    after = before
    prior_guids = {spirit["guid"] for spirit in active}

    def confirmed():
        nonlocal after
        if not same_context():
            return True
        after = _state(world, fields)
        observed = after["spirits"]
        if operation == "recall":
            return after["spirit_count"] == count - 1 and all(spirit["guid"] != linked["guid"] for spirit in observed)
        return (after["spirit_count"] == count + 1
                and any(spirit["guid"] not in prior_guids and spirit["target_guid"] == str(guid) for spirit in observed))

    seen = play._wait(confirmed, max(0.0, deadline - time.monotonic()), step=0.1)
    if not same_context():
        return dict(result, status="session_changed")
    applied = "assigned" if operation == "send" else "recalled"
    unconfirmed = "assignment_unconfirmed" if operation == "send" else "recall_unconfirmed"
    return dict(result, status=applied if seen else unconfirmed, after=after)


def execute(world, args, positional, options, fields, reaction_fields):
    status_only = positional == ["status"]
    targeted = len(positional) == 2 and positional[0] in ("send", "recall")
    if (not (status_only or targeted) or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout"} or (status_only and options)
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(USAGE)

    play, caster, map_id = world.play, world.char_guid, world.map_id

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and map_id is not None and play.pending_worldport is None and play.me() is not None)

    operation = positional[0]
    preview = "preview" in options
    result = {"spell_id": SPELL, "operation": operation, "preview": preview, "request_sent": False}
    if not same_context():
        result["status"] = "unavailable"
    elif status_only:
        result.update(_inspect(world, fields))
    elif play.is_dead() or play.on_taxi() or world._mguid() != caster or world.pos is None:
        result["status"] = "unavailable"
    elif SPELL not in play.known_spells:
        result["status"] = "spell_not_learned" if play.spellbook_seen else "spellbook_unavailable"
    else:
        before = _state(world, fields)
        result["before"] = before
        if operation == "recall" and positional[1].casefold() == "all":
            result = _recall_all(world, fields, result, before, preview, timeout, same_context)
        else:
            result = _targeted(world, fields, reaction_fields, operation, positional[1], preview, timeout, before,
                               result, same_context)
    emit_data(world, "storm_earth_fire", result)
