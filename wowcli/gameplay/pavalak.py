"""Observe and use General Pa'valak's native Siege Explosives."""

import math
import time

from wowcli.gameplay.casting import ground_destination
from wowcli.session import emit_data


MAP_ID = 1011
PAVALAK, BOMB = 61485, 61452
BULWARK, CARRYING, THROW, EXPLOSION = 119476, 119386, 119393, 119395
ARMED = 119702
SPELLCLICK = 0x01000000
NOT_SELECTABLE = 0x02000000
PICKUP_RANGE = 3.3
APPROACH_WINDOW = 3.5  # A dropped explosive arms five seconds after spawning.
_USAGE = "usage: pavalak status | pickup [GUID] | throw [X,Y,Z], with optional timeout=SECONDS"


def _aura(world, guid, spell):
    return next((row for _, row in world.play.combat.auras.get(guid, {}).values()
                 if row["spell_id"] == spell), None)


def _boss(world):
    return world.play.nearest(PAVALAK, ("unit",), pred=lambda obj: obj.position() is not None)


def _clickable(obj):
    return obj.alive() and bool(obj.npc_flags & SPELLCLICK) and not obj.unit_flags & NOT_SELECTABLE


def _bombs(world):
    return sorted((obj for obj in world.play.objects_of(BOMB, ("unit",))
                   if obj.alive() and obj.position() is not None),
                  key=lambda obj: (math.dist(world.pos, obj.position()), obj.guid))


def _unavailable(world):
    play = world.play
    return (world.map_id != MAP_ID or world.pos is None or play.pending_worldport is not None or play.is_dead()
            or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi())


def _status(world):
    boss = _boss(world)
    general = None
    if boss is not None:
        shield = _aura(world, boss.guid, BULWARK)
        amounts = shield.get("effect_amounts", []) if shield else []
        general = {"guid": str(boss.guid), "position": boss.position(), "health": boss.health,
                   "max_health": boss.max_health, "bulwark": shield is not None,
                   "shield_reported_amount": amounts[0] if amounts else None}
    return {"boss": general, "carrying": _aura(world, world.char_guid, CARRYING) is not None,
            "bombs": [{"guid": str(obj.guid), "position": obj.position(), "clickable": _clickable(obj),
                       "armed": _aura(world, obj.guid, ARMED) is not None,
                       "distance": round(math.dist(world.pos, obj.position()), 2)} for obj in _bombs(world)]}


def _pickup(world, requested, remaining):
    play = world.play
    if _aura(world, world.char_guid, CARRYING):
        return {"status": "already_carrying"}
    tried = set()
    unreachable = None

    def candidate():
        if requested is not None:
            obj = play.objs.get(requested)
            if obj is None or obj.entry != BOMB or obj.position() is None or not _clickable(obj):
                return None
            return obj
        return next((obj for obj in _bombs(world) if obj.guid not in tried and _clickable(obj)), None)

    while remaining():
        bomb = candidate()
        if bomb is None:
            if requested is not None:
                return {"status": "bomb_unavailable"}
            play._wait(lambda: _unavailable(world) or candidate() is not None, remaining(), step=0.15)
            if _unavailable(world):
                return {"status": "character_unavailable"}
            bomb = candidate()
            if bomb is None:
                break

        guid = bomb.guid

        def point():
            obj = play.objs.get(guid)
            return obj.position() if obj is not None and _clickable(obj) else None

        if math.dist(world.pos, bomb.position()) > PICKUP_RANGE:
            play.walk_to(point, PICKUP_RANGE, "pavalak", ["pickup", str(guid)], fail="return",
                         timeout=min(APPROACH_WINDOW, remaining()), abort_fn=lambda: _unavailable(world),
                         require_path=True)
        if _unavailable(world):
            return {"status": "character_unavailable"}
        position = point()
        if not remaining():
            break
        if position is not None and math.dist(world.pos, position) <= PICKUP_RANGE + 0.5:
            world.spellclick(guid)
            play._wait(lambda: _unavailable(world) or _aura(world, world.char_guid, CARRYING),
                       min(2.0, remaining()))
            if _aura(world, world.char_guid, CARRYING):
                return {"status": "picked_up", "bomb_guid": str(guid)}
            if _unavailable(world):
                return {"status": "character_unavailable", "bomb_guid": str(guid)}
            if requested is not None:
                return {"status": "pickup_unconfirmed", "bomb_guid": str(guid)}
        elif requested is not None:
            return {"status": "bomb_expired" if position is None else "bomb_unreachable", "bomb_guid": str(guid)}
        elif position is not None:
            unreachable = guid
        tried.add(guid)
    if unreachable is not None:
        return {"status": "bomb_unreachable", "bomb_guid": str(unreachable)}
    return {"status": "bomb_unavailable"}


def _throw(world, destination, remaining):
    play = world.play
    own_guid = world.char_guid
    if not _aura(world, own_guid, CARRYING):
        return {"status": "no_explosive"}
    boss = _boss(world)
    if destination is None:
        if boss is None or not boss.alive():
            return {"status": "boss_unavailable"}
        destination = boss.position()

    combat = world.combat_log
    after = combat.sequence
    result = {"destination": destination}
    if not remaining():
        return dict(result, status="timed_out")
    cast = world.casts.run(world, THROW, None, min(5.0, remaining()), destination=destination)
    result["cast"] = cast
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def hits():
        return [row for row in combat.events if row["sequence"] > after and row.get("spell_id") == EXPLOSION
                and row["source_guid"] == str(own_guid)]

    play._wait(lambda: _unavailable(world) or (not _aura(world, own_guid, CARRYING) and hits()),
               min(3.0, remaining()), step=0.1)
    if _aura(world, own_guid, CARRYING):
        return dict(result, status="consumption_unconfirmed")
    impacts = hits()
    return dict(result, status="detonated" if impacts else "throw_confirmed", impacts=impacts,
                boss_hit=bool(boss and any(hit["target_guid"] == str(boss.guid) for hit in impacts)))


def execute(world, args):
    arguments = list(args)
    timeout = 18.0
    if arguments and arguments[-1].startswith("timeout="):
        timeout = float(arguments.pop().partition("=")[2])
    if (not arguments or len(arguments) > 2 or arguments[0] not in ("status", "pickup", "throw")
            or (len(arguments) == 2 and arguments[0] == "status")
            or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(_USAGE)
    action = arguments[0]
    target = arguments[1] if len(arguments) == 2 else None
    if target is not None and action == "pickup":
        if not target.isdecimal() or not 0 < int(target) < 1 << 64:
            raise ValueError(_USAGE)
        target = int(target)
    elif target is not None:
        target = ground_destination(target)

    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    elif action == "status":
        result = dict(_status(world), status="inside")
    elif _unavailable(world):
        result = {"status": "character_unavailable"}
    else:
        deadline = time.monotonic() + timeout

        def remaining():
            return max(0.0, deadline - time.monotonic())

        outcome = _pickup(world, target, remaining) if action == "pickup" else _throw(world, target, remaining)
        result = dict(_status(world), **outcome) if world.map_id == MAP_ID and world.pos is not None else outcome
    emit_data(world, "pavalak_result", dict(result, action=action, map_id=world.map_id))
