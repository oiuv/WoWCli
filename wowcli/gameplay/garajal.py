"""Play Gara'jal's Spirit Totem and Banishment mechanics."""

import math
import time

from wowcli.session import emit_data


MAP_ID, BOSS = 1008, 60143
TOTEM, SHADOWY_MINION, SEVERER = 60240, 60184, 62003
CROSSOVER, THREAD, REVITALIZED, RETURN = 116161, 116227, 120717, 120715
BANISHMENT, SOUL_CUT = 116272, 116278
VOODOO, FRAIL_SOUL, FRENZY = 122151, 117723, 117752
_IN_COMBAT = 0x00080000
_TOTEM_RANGE = 4.8
_USAGE = "usage: garajal status | enter SPELL_ID [GUID] | return | sever SPELL_ID [GUID] [timeout=SECONDS]"


def _auras(world, guid):
    return {row["spell_id"]: (seen, row) for seen, row in world.play.combat.auras.get(guid, {}).values()}


def _remaining(aura):
    if aura is None:
        return None
    seen, row = aura
    value = row["remaining_ms"]
    return None if value is None else max(0, value - int((time.monotonic() - seen) * 1000))


def _realm(auras):
    if BANISHMENT in auras:
        return "banished"
    return "spirit" if CROSSOVER in auras else "physical"


def _objects(world, entry):
    return sorted((obj for obj in world.play.objects_of(entry, ("unit",))
                   if obj.alive() and obj.position() is not None),
                  key=lambda obj: (math.dist(world.pos, obj.position()), obj.guid))


def _describe(world, unit):
    point = unit.position()
    return {"guid": str(unit.guid), "position": point, "health": unit.health, "max_health": unit.max_health,
            "distance": round(math.dist(world.pos, point), 2), "attackable": unit.attackable()}


def _status(world):
    play = world.play
    boss = play.nearest(BOSS, ("unit",), pred=lambda obj: obj.position() is not None)
    own = _auras(world, world.char_guid)
    player = play.objs.get(world.char_guid)
    state = {"realm": _realm(own), "voodoo_doll": VOODOO in own, "frail_soul": FRAIL_SOUL in own,
             "return_ready": REVITALIZED in own and CROSSOVER in own,
             "spirit_remaining_ms": _remaining(own.get(THREAD)), "banishment_remaining_ms": _remaining(own.get(SOUL_CUT)),
             "health": player.health if player else None, "max_health": player.max_health if player else None}
    state["boss"] = (dict(_describe(world, boss), in_combat=bool(boss.unit_flags & _IN_COMBAT),
                          frenzy=FRENZY in _auras(world, boss.guid)) if boss else None)
    for name, entry in (("totems", TOTEM), ("spirit_minions", SHADOWY_MINION), ("severers", SEVERER)):
        state[name] = [_describe(world, obj) for obj in _objects(world, entry)]
    return state


def _available(world):
    play = world.play
    return (world.map_id == MAP_ID and world.pos is not None and play.pending_worldport is None
            and not (play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()))


def _entry_block(world):
    own = _auras(world, world.char_guid)
    if _realm(own) != "physical":
        return "already_in_spirit_realm"
    if VOODOO in own:
        return "voodoo_doll"
    if FRAIL_SOUL in own:
        return "frail_soul"
    boss = world.play.nearest(BOSS, ("unit",))
    if boss is not None and FRENZY in _auras(world, boss.guid):
        return "boss_frenzied"
    return None


def _select(world, entry, guid):
    return next((obj for obj in _objects(world, entry) if obj.attackable() and (guid is None or obj.guid == guid)), None)


def _strike(world, target, spell, remaining, outcome_seen):
    world.play.face(target.position())
    if not remaining():
        return {"status": "timed_out"}
    log = world.combat_log
    after = log.sequence
    cast = world.casts.run(world, spell, target.guid, min(8.0, remaining()))
    result = {"target_guid": str(target.guid), "cast": cast}
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def receipt(kind):
        return next((row for row in reversed(log.events) if row["sequence"] > after and row["type"] == kind
                     and row["source_guid"] == str(world.char_guid) and row["target_guid"] == str(target.guid)
                     and (kind == "kill" or row.get("spell_id") == spell)), None)

    world.play._wait(lambda: not _available(world) or outcome_seen() or receipt("damage") or receipt("kill"),
                     min(2.5, remaining()), step=0.1)
    hit = receipt("damage")
    if receipt("kill") or hit and hit.get("overkill", 0) > 0:
        world.play._wait(lambda: not _available(world) or outcome_seen(), min(2.0, remaining()), step=0.1)
    kill = receipt("kill")
    status = "destroyed" if kill or hit and hit.get("overkill", 0) > 0 else "hit" if hit else "impact_unconfirmed"
    return dict(result, status=status, impact=hit, kill=kill)


def _enter(world, spell, guid, remaining):
    play = world.play
    failure = _entry_block(world)
    if failure:
        return {"status": failure}
    if guid is None and _select(world, TOTEM, None) is None:
        play._wait(lambda: not _available(world) or _entry_block(world) or _select(world, TOTEM, None),
                   remaining(), step=0.2)
    if not _available(world):
        return {"status": "character_unavailable"}
    failure = _entry_block(world)
    if failure:
        return {"status": failure}
    totem = _select(world, TOTEM, guid)
    if totem is None:
        return {"status": "totem_unavailable"}

    def point():
        obj = play.objs.get(totem.guid)
        return obj.position() if obj is not None and obj.alive() and obj.attackable() else None

    if math.dist(world.pos, totem.position()) > _TOTEM_RANGE:
        play.walk_to(point, _TOTEM_RANGE, "garajal", ["enter", str(spell), str(totem.guid)], timeout=remaining(),
                     abort_fn=lambda: not _available(world) or _entry_block(world) or point() is None,
                     fail="return", require_path=True)
    if not _available(world):
        return {"status": "character_unavailable"}
    failure = _entry_block(world)
    if failure:
        return {"status": failure}
    final_point = point()
    if final_point is None:
        return {"status": "totem_unavailable"}
    if math.dist(world.pos, final_point) > _TOTEM_RANGE + 0.5:
        return {"status": "totem_unreachable", "target_guid": str(totem.guid)}

    def crossed():
        own = _auras(world, world.char_guid)
        return CROSSOVER in own and THREAD in own

    result = _strike(world, play.objs[totem.guid], spell, remaining, crossed)
    if crossed():
        result["status"] = "entered"
    elif result["status"] == "destroyed":
        result["status"] = "crossing_unconfirmed"
    return result


def _return(world, remaining):
    own = _auras(world, world.char_guid)
    if _realm(own) != "spirit":
        return {"status": "crossing_inactive"}
    if REVITALIZED not in own:
        return {"status": "healing_required"}
    cast = world.casts.run(world, RETURN, None, min(8.0, remaining()))
    if cast["status"] != "executed":
        return {"status": cast["status"], "cast": cast}

    def returned():
        own = _auras(world, world.char_guid)
        return CROSSOVER not in own and THREAD not in own and not world.play.is_dead()

    world.play._wait(lambda: not _available(world) or returned(), min(4.0, remaining()), step=0.1)
    return {"status": "returned" if returned() else "return_unconfirmed", "cast": cast}


def _sever(world, spell, guid, remaining):
    initial = _realm(_auras(world, world.char_guid))
    if initial == "physical":
        return {"status": "spirit_realm_required"}
    severer = _select(world, SEVERER, guid)
    if severer is None:
        return {"status": "severer_unavailable"}

    def freed():
        return initial == "banished" and _realm(_auras(world, world.char_guid)) == "physical" and not world.play.is_dead()

    result = _strike(world, severer, spell, remaining, freed)
    if result["status"] == "destroyed" and freed():
        result["status"] = "banishment_ended"
    return result


def _number(value, upper):
    if not value.isdecimal() or not 0 < int(value) < upper:
        raise ValueError(_USAGE)
    return int(value)


def execute(world, arguments):
    args = list(arguments)
    timeout = None
    if args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(_USAGE)
    if not args or args[0] not in ("status", "enter", "return", "sever"):
        raise ValueError(_USAGE)
    action = args[0]
    targeting = action in ("enter", "sever")
    if len(args) not in ((2, 3) if targeting else (1,)) or action == "status" and timeout is not None:
        raise ValueError(_USAGE)
    spell = _number(args[1], 1 << 32) if targeting else None
    guid = _number(args[2], 1 << 64) if len(args) == 3 else None

    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    elif action == "status":
        result = dict(_status(world), status="inside")
    elif not _available(world):
        result = {"status": "character_unavailable"}
    else:
        deadline = time.monotonic() + (timeout if timeout is not None else 52.0 if action == "enter" else 18.0)

        def remaining():
            return max(0.0, deadline - time.monotonic())

        if action == "enter":
            outcome = _enter(world, spell, guid, remaining)
        elif action == "return":
            outcome = _return(world, remaining)
        else:
            outcome = _sever(world, spell, guid, remaining)
        result = dict(_status(world), **outcome) if world.map_id == MAP_ID and world.pos is not None else outcome
    emit_data(world, "garajal_result", dict(result, action=action, map_id=world.map_id))
