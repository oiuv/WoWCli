"""Impaling Spears, Amber Prisons, and Corrosive Resin in Heart of Fear."""

import math
import time

from wowcli.gameplay.casting import ground_destination
from wowcli.session import emit_data


MAP_ID = 1009
BOSS, RACK, PRISON, RESIN_POOL, WIND_BOMB = 62397, 212386, 62531, 67046, 67053
SPEAR_READY, SPEAR = 122220, 122224
TRAPPED, RESIDUE, RESIN = 121885, 122055, 122064
WATCHFUL_EYE = (125933, 125935, 125936)
ADDS = {65498: "battle-mender", 65499: "amber-trapper", 65500: "blademaster"}
_SPELLCLICK, _IN_COMBAT = 0x01000000, 0x00080000
_INTERACT_RANGE = 3.0
_USAGE = ("usage: meljarak status | take-spear [RACK_GUID] | spear ADD_GUID | free ALLY_OR_PRISON_GUID | "
          "clear-resin X,Y,Z (actions accept timeout=SECONDS)")


def _auras(world, guid):
    return {row["spell_id"]: row for _, row in world.play.combat.auras.get(guid, {}).values()}


def _own(world):
    return _auras(world, world.char_guid)


def _ready(world):
    play = world.play
    return (world.map_id == MAP_ID and world.pos is not None and play.pending_worldport is None
            and not (play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()))


def _boss(world):
    return world.play.nearest(BOSS, ("unit",), pred=lambda obj: obj.alive())


def _eye(world, boss):
    if boss is None:
        return None, ()
    auras = _auras(world, boss.guid)
    spell = next((aura for aura in reversed(WATCHFUL_EYE) if aura in auras), None)
    if spell == WATCHFUL_EYE[0]:
        group = world.party.group or {}
        difficulty = group.get("raid_difficulty", world.raid_difficulty)
        return spell, (3,) if difficulty in (5, 6) else (4,) if difficulty in (3, 4) else (3, 4)
    if spell == WATCHFUL_EYE[1]:
        return spell, (2,)
    if spell == WATCHFUL_EYE[2]:
        return spell, (0,)
    return None, ()


def _adds(world):
    return [obj for entry in ADDS for obj in world.play.objects_of(entry, ("unit",)) if obj.alive()]


def _party(world):
    group = world.party.group or {}
    names = {world.char_guid: world.char_name}
    names.update((int(row["guid"]), row["name"]) for row in group.get("members", ()))
    return names


def _visible_player(world, guid):
    obj = world.play.objs.get(guid)
    return obj if obj is not None and obj.kind == "player" and obj.alive() else None


def _prisons(world, creator_field):
    party = _party(world)
    trapped = {}
    for guid, slots in world.play.combat.auras.items():
        if not any(row["spell_id"] == TRAPPED for _, row in slots.values()):
            continue
        if guid == world.char_guid:
            point = world.pos if not world.play.is_dead() else None
        else:
            player = _visible_player(world, guid)
            point = player.position() if player is not None else None
        if point is not None:
            trapped[guid] = point
    for obj in world.play.objects_of(PRISON, ("unit",)):
        if not obj.alive():
            continue
        creator = obj.u64(creator_field)
        if not creator:
            # Native prisons can arrive without a creator field. The rooted
            # owner is at the summon position. Require one observed match.
            nearby = [guid for guid, point in trapped.items() if math.dist(obj.position(), point) <= 2.0]
            creator = nearby[0] if len(nearby) == 1 else None
        owner = creator if creator in trapped and creator in party else None
        yield obj, owner, party.get(owner)


def _racks(world, flags_field):
    return [obj for obj in world.play.objects_of(RACK, ("go",)) if not obj.u32(flags_field) & 0x10]


def _resin(world):
    return _own(world).get(RESIN, {}).get("stacks_or_charges", 0)


def _hazards(world, entry):
    return [{"guid": str(obj.guid), "position": obj.position()}
            for obj in world.play.objects_of(entry, ("unit",)) if obj.alive()]


def _status(world, flags_field, creator_field):
    boss = _boss(world)
    eye, limits = _eye(world, boss)
    own = _own(world)
    adds = [{"guid": str(obj.guid), "role": ADDS[obj.entry], "position": obj.position(), "health": obj.health,
             "attackable": obj.attackable(), "speared": SPEAR in _auras(world, obj.guid)} for obj in _adds(world)]
    return {
        "boss": {"guid": str(boss.guid), "position": boss.position(), "health": boss.health,
                 "in_combat": bool(boss.unit_flags & _IN_COMBAT)} if boss else None,
        "watchful_eye": eye, "control_limits": list(limits), "speared_count": sum(row["speared"] for row in adds),
        "spear_ready": SPEAR_READY in own, "trapped": TRAPPED in own, "residue": RESIDUE in own,
        "resin_stacks": _resin(world), "adds": adds,
        "racks": [{"guid": str(obj.guid), "position": obj.position()} for obj in _racks(world, flags_field)],
        "prisons": [{"guid": str(obj.guid), "position": obj.position(), "clickable": bool(obj.npc_flags & _SPELLCLICK),
                     "owner_guid": str(owner) if owner is not None else None, "owner_name": name}
                    for obj, owner, name in _prisons(world, creator_field)],
        "resin_pools": _hazards(world, RESIN_POOL), "wind_bombs": _hazards(world, WIND_BOMB),
    }


def _approach(world, at, abort, action, target, remaining):
    point = at()
    if point is not None and math.dist(world.pos, point) > _INTERACT_RANGE:
        world.play.walk_to(at, _INTERACT_RANGE, "meljarak", [action, str(target)],
                           timeout=remaining(), fail="return", abort_fn=abort, require_path=True,
                           allow_ground_links=False)
    if abort():
        return "interaction_unavailable"
    if math.dist(world.pos, at()) > _INTERACT_RANGE + 0.5:
        return "interaction_unreachable"
    return None if remaining() > 0 else "timed_out"


def _take_spear(world, guid, flags_field, remaining):
    if SPEAR_READY in _own(world):
        return {"status": "spear_already_ready"}
    racks = [obj for obj in _racks(world, flags_field) if guid is None or obj.guid == guid]
    if not racks:
        return {"status": "rack_unavailable"}
    rack = min(racks, key=lambda obj: (math.dist(world.pos, obj.position()), obj.guid))
    result = {"rack_guid": str(rack.guid)}

    def at():
        return next((obj.position() for obj in _racks(world, flags_field) if obj.guid == rack.guid), None)

    unavailable = lambda: not _ready(world) or TRAPPED in _own(world) or at() is None
    failure = _approach(world, at, unavailable, "take-spear", rack.guid, remaining)
    if failure:
        return dict(result, status=failure)
    world.gameobject_use(rack.guid)
    confirmed = world.play._wait(lambda: SPEAR_READY in _own(world), min(3.0, remaining()), step=0.1)
    return dict(result, status="spear_ready" if confirmed else "rack_use_unconfirmed")


def _spear(world, guid, remaining):
    if SPEAR_READY not in _own(world):
        return {"status": "spear_not_ready"}
    adds = _adds(world)
    target = next((obj for obj in adds if obj.guid == guid and obj.attackable()), None)
    if target is None:
        return {"status": "add_unavailable"}
    result = {"target_guid": str(guid)}
    if SPEAR in _auras(world, guid):
        return dict(result, status="already_speared")
    _, limits = _eye(world, _boss(world))
    if limits and sum(SPEAR in _auras(world, obj.guid) for obj in adds) >= min(limits):
        return dict(result, status="control_limit_reached")
    world.play.face(target.position())
    world.set_selection(guid)  # The native spell script validates the selected target.
    cast = world.casts.run(world, SPEAR, guid, min(6.0, remaining()))
    result["cast"] = cast
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def controlled():
        current = world.play.objs.get(guid)
        return current is not None and current.alive() and SPEAR in _auras(world, guid)

    world.play._wait(controlled, min(2.5, remaining()), step=0.1)
    # Watchful Eye checks the raid's combined controls once per second.
    # Allow it to clear the aura before reporting control.
    if controlled():
        settle = min(1.2, remaining())
        world.play._wait(lambda: not _ready(world) or not controlled(), settle, step=0.1)
        if not controlled():
            return dict(result, status="control_lost")
        if settle >= 1.2 and _ready(world):
            return dict(result, status="add_controlled")
    return dict(result, status="control_unconfirmed")


def _free(world, target, creator_field, remaining):
    if RESIDUE in _own(world):
        return {"status": "amber_residue"}
    matches = [(obj, owner) for obj, owner, name in _prisons(world, creator_field)
               if owner is not None and obj.npc_flags & _SPELLCLICK
               and (target in (str(obj.guid), str(owner)) or (name and target.casefold() == name.casefold()))]
    if not matches:
        return {"status": "prison_unavailable"}
    if len({owner for _, owner in matches}) != 1:
        return {"status": "prison_ambiguous"}
    # Simultaneous trap casts can spawn several prisons for the same ally.
    prison, owner = min(matches, key=lambda row: (math.dist(world.pos, row[0].position()), row[0].guid))
    result = {"prison_guid": str(prison.guid), "owner_guid": str(owner)}

    def at():
        return next((obj.position() for obj, trapped, _ in _prisons(world, creator_field)
                     if obj.guid == prison.guid and trapped == owner
                     and obj.npc_flags & _SPELLCLICK), None)

    unavailable = lambda: not _ready(world) or bool({TRAPPED, RESIDUE} & _own(world).keys()) or at() is None
    failure = _approach(world, at, unavailable, "free", prison.guid, remaining)
    if failure:
        return dict(result, status=failure)
    world.spellclick(prison.guid)

    def freed():
        return (_ready(world) and RESIDUE in _own(world) and _visible_player(world, owner) is not None
                and TRAPPED not in _auras(world, owner) and prison.guid not in world.play.objs)

    world.play._wait(freed, min(3.0, remaining()), step=0.1)
    return dict(result, status="ally_freed" if freed() else "rescue_unconfirmed")


def _clear_resin(world, point, remaining):
    before = _resin(world)
    if not before:
        return {"status": "no_resin"}
    movement = world.play.walk_to(lambda: point, 1.0, "meljarak", ["clear-resin"], timeout=remaining(),
                                  abort_fn=lambda: not _ready(world) or TRAPPED in _own(world) or not _resin(world),
                                  fail="return", require_path=True, allow_ground_links=False)
    after = _resin(world)
    if not _ready(world):
        status = "character_unavailable"
    elif not after:
        status = "resin_cleared"
        if movement == "abort":
            movement = "stopped_when_clear"
    else:
        status = "resin_partially_cleared" if after < before else "resin_unchanged"
    return {"status": status, "destination": point, "movement": movement, "initial_resin_stacks": before}


def _guid(value):
    if not value.isascii() or not value.isdecimal() or not 0 < int(value) < 1 << 64:
        raise ValueError(_USAGE)
    return int(value)


def _parse(args):
    args = list(args)
    timeout = None
    if args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError(_USAGE)
    if args == ["status"] and timeout is None:
        return "status", None, None
    if not args:
        raise ValueError(_USAGE)
    action = args[0]
    if action == "take-spear" and len(args) in (1, 2):
        target = _guid(args[1]) if len(args) == 2 else None
    elif action == "spear" and len(args) == 2:
        target = _guid(args[1])
    elif action == "free" and len(args) == 2:
        target = str(_guid(args[1])) if args[1].isdecimal() else args[1]
    elif action == "clear-resin" and len(args) == 2:
        target = ground_destination(args[1])
    else:
        raise ValueError(_USAGE)
    return action, target, timeout if timeout is not None else 20.0


def execute(world, args, flags_field, creator_field):
    action, target, timeout = _parse(args)
    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    else:
        if action == "status":
            result = {"status": "inside"}
        elif not _ready(world):
            result = {"status": "character_unavailable"}
        elif TRAPPED in _own(world):
            result = {"status": "trapped"}
        elif _boss(world) is None:
            result = {"status": "boss_unavailable"}
        else:
            deadline = time.monotonic() + timeout

            def remaining():
                return max(0.0, deadline - time.monotonic())

            if action == "take-spear":
                result = _take_spear(world, target, flags_field, remaining)
            elif action == "spear":
                result = _spear(world, target, remaining)
            elif action == "free":
                result = _free(world, target, creator_field, remaining)
            else:
                result = _clear_resin(world, target, remaining)
        if world.map_id == MAP_ID and world.pos is not None:
            result = dict(_status(world, flags_field, creator_field), **result)
    emit_data(world, "meljarak_result", dict(result, action=action, map_id=world.map_id))
