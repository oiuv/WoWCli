"""Wild Mushroom placement, stored healing, and native release outcomes."""

import math
import time

from wowcli.gameplay import casting, combat_log, targeting
from wowcli.session import emit_data


MUSHROOM_ENTRY = 47649
BALANCE_PLANT = 88747
RESTORATION_PLANT = 145205
GLYPH_PLANT = 147349
EFFLORESCENCE_GLYPH_ID = 1062
EFFLORESCENCE_AURA = 145529
STORED_HEALING = 138616
ACTIONS = {"bloom": (102791, 102792, "heal"), "detonate": (88751, 78777, "damage")}
PLACEMENT_SPELLS = (GLYPH_PLANT, RESTORATION_PLANT, BALANCE_PLANT)
CAST_RANGE = 40.0
DEFAULT_TIMEOUT = 6.0
USAGE = ("usage: wild-mushroom | wild-mushroom plant [ALLY|self|at=X,Y,Z] [preview=1] [timeout=SECONDS] | "
         "wild-mushroom bloom|detonate [preview=1] [timeout=SECONDS]")


def _owned(world, owner_fields):
    for unit in world.play.objs.values():
        if unit.kind != "unit" or unit.entry != MUSHROOM_ENTRY or not unit.alive():
            continue
        owner = unit.u64(owner_fields[0]) or unit.u64(owner_fields[1])
        if not owner:
            caster, spell = world.combat_log.summons.get(unit.guid, (0, 0))
            if spell in PLACEMENT_SPELLS:
                owner = caster
        if owner == world.char_guid:
            yield unit


def _view(world, unit):
    position = unit.position()
    distance = math.dist(world.pos, position) if world.pos is not None and position is not None else None
    reach = world.play.me().combat_reach + unit.combat_reach
    charge = None
    for aura in world.play.combat.snapshot(unit.guid)["auras"]:
        amounts = aura["effect_amounts"]
        if (aura["spell_id"] == STORED_HEALING and aura["caster_guid"] == str(world.char_guid)
                and aura["effect_mask"] & 2 and aura["remaining_ms"] != 0 and len(amounts) > 1):
            charge = int(amounts[1])
            break
    return {"guid": str(unit.guid), "position": position,
            "distance_yards": round(distance, 2) if distance is not None else None,
            "in_cast_range": distance < CAST_RANGE + reach if distance is not None else None,
            "stored_healing": charge}


def _uses_ground(play, caster, spell):
    if spell != RESTORATION_PLANT:
        return spell is not None
    layout = play.talent_layout
    if layout is not None and layout.active_group is not None:
        return EFFLORESCENCE_GLYPH_ID in layout.groups[layout.active_group].glyph_ids
    return any(aura["spell_id"] == EFFLORESCENCE_AURA and aura["remaining_ms"] != 0
               for aura in play.combat.snapshot(caster)["auras"])


def _placement(world, ground, target, at):
    if not ground and at is not None:
        return {"status": "ally_target_required"}, None, None
    if ground and target is not None and target.casefold() != "self":
        return {"status": "ground_position_required"}, None, None
    guid, destination = None, None
    if not ground:
        guid = targeting.resolve(world, target or "self")
        anchor = world.play.objs.get(guid)
        if anchor is None or anchor.kind not in ("player", "unit") or not anchor.alive():
            return {"status": "ally_not_visible"}, None, None
        position = world.pos if guid == world.char_guid else anchor.position()
        reach = world.play.me().combat_reach + anchor.combat_reach
    else:
        position = destination = at if at is not None else world.pos
        reach = 0
    if position is None:
        return {"status": "position_unavailable"}, None, None
    distance = math.dist(world.pos, position)
    bounds = {"position": position, "target_guid": str(guid) if guid is not None else None,
              "distance_yards": round(distance, 2)}
    if distance >= CAST_RANGE + reach:
        bounds["status"] = "out_of_range"
    return bounds, guid, destination


def _release(world, action, consumed, after):
    _, effect, kind = ACTIONS[action]
    events = [event for event in world.combat_log.events
              if event["sequence"] > after and event["type"] == kind
              and event["source_guid"] == str(world.char_guid) and event["spell_id"] == effect]
    rows = {"effect_spell_id": effect, "effects": events, "consumed_guids": sorted(consumed)}
    if kind == "heal":
        rows["healing"] = combat_log.healing_totals(events)
    return rows


def _run(world, action, target, at, preview, timeout, owner_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"action": action, "request_sent": False, "preview": preview}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    plant = next((spell for spell in PLACEMENT_SPELLS if spell in play.known_spells), None)
    known = {mode: data[0] for mode, data in ACTIONS.items() if data[0] in play.known_spells}
    ground = _uses_ground(play, caster, plant)
    before = {unit.guid: _view(world, unit) for unit in _owned(world, owner_fields)}
    placement_target = ("ground" if ground else "ally") if plant is not None else None
    result.update(map_id=map_id, placement_spell_id=plant, placement_target=placement_target,
                  available_actions=known, mushrooms=list(before.values()))
    if action == "state":
        return dict(result, status="observed")
    spell = plant if action == "plant" else known.get(action)
    if spell is None:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")
    result["spell_id"] = spell
    target_guid, destination = None, None
    in_range = {guid for guid, row in before.items() if row["in_cast_range"]}
    if action == "plant":
        placement, target_guid, destination = _placement(world, ground, target, at)
        result.update(placement)
        if "status" in placement:
            return result
    elif not in_range:
        return dict(result, status="no_visible_mushroom" if not before else "out_of_range")

    cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    # Bloom's heal packets can precede the cast confirmation.
    after = world.combat_log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, target_guid, timeout, destination=destination, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    current = {}

    def confirmed():
        if not same_session():
            return True
        current.clear()
        current.update({unit.guid: unit for unit in _owned(world, owner_fields)})
        return bool(current.keys() - before) if action == "plant" else in_range.isdisjoint(current)

    play._wait(confirmed, max(0.0, deadline - time.monotonic()), step=0.1)
    if not same_session():
        return dict(result, status="session_changed")
    fresh = current.keys() - before
    result["mushrooms"] = [_view(world, unit) for unit in current.values()]
    if action == "plant":
        return dict(result, status="planted" if fresh else "placement_unconfirmed",
                    planted_guids=sorted(str(guid) for guid in fresh))

    consumed = {str(guid) for guid in in_range - current.keys()}
    status = "consumed" if len(consumed) == len(in_range) else "partially_consumed" if consumed else "consumption_unconfirmed"
    return dict(result, status=status, **_release(world, action, consumed, after))


def execute(world, args, positional, options, owner_fields):
    action = positional[0] if positional else "state"
    if (action not in ("state", "plant", *ACTIONS) or (action == "state" and args)
            or len(positional) + ("at" in options) > (2 if action == "plant" else 1)
            or len(args) != len(positional) + len(options)
            or set(options) - {"at", "preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("wild-mushroom timeout must be finite and positive")
    target = positional[1] if len(positional) == 2 else None
    at = casting.ground_destination(options["at"]) if "at" in options else None
    emit_data(world, "wild_mushroom", _run(world, action, target, at, "preview" in options, timeout, owner_fields))
