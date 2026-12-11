"""Start the Siege of Niuzao Temple defense and use Mantid Tar Kegs."""

import math
import time

from wowcli.gameplay.casting import ground_destination
from wowcli.session import emit_data


MAP_ID = 1011
YANG, KEG, PUDDLE = 61620, 61817, 61579
COMMANDER, AMBERWING = 61634, 61699
WAVE_ENEMIES = (63106, 61670, 61701)
ENEMIES = (*WAVE_ENEMIES, COMMANDER, AMBERWING)
CARRYING, THROW, SUMMON, CAUSTIC_TAR = 123032, 123039, 123112, 120270
GOSSIP, SPELLCLICK = 0x00000001, 0x01000000
IMMUNE_TO_PLAYERS, NOT_SELECTABLE = 0x00000100, 0x02000000
START_TEXT_ID = 2475
START_TEXT = "We're ready to defend!"
INTERACTION_RANGE = 3.3
_USAGE = "usage: vojak status | start | pickup [GUID] | throw X,Y,Z|GUID [timeout=SECONDS]"


def _unavailable(world):
    play = world.play
    return (world.map_id != MAP_ID or world.pos is None or play.pending_worldport is not None or play.is_dead()
            or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi())


def _live(obj):
    return obj is not None and obj.alive() and obj.position() is not None


def _can_pickup(obj):
    return _live(obj) and bool(obj.npc_flags & SPELLCLICK) and not obj.unit_flags & NOT_SELECTABLE


def _visible(world, entries):
    return sorted((obj for entry in entries for obj in world.play.objects_of(entry, ("unit",)) if _live(obj)),
                  key=lambda obj: (math.dist(world.pos, obj.position()), obj.guid))


def _auras(world, guid, spell):
    return [row for _, row in world.play.combat.auras.get(guid, {}).values() if row["spell_id"] == spell]


def _unit(obj):
    return {"guid": str(obj.guid), "entry": obj.entry, "position": obj.position()}


def _status(world):
    yang = world.play.nearest(YANG, ("unit",), pred=_live)
    return {"yang": dict(_unit(yang), can_start=bool(yang.npc_flags & GOSSIP)) if yang else None,
            "carrying": bool(_auras(world, world.char_guid, CARRYING)),
            "kegs": [_unit(keg) for keg in _visible(world, (KEG,)) if _can_pickup(keg)],
            "enemies": [dict(_unit(enemy), health=enemy.health,
                             tarred=bool(_auras(world, enemy.guid, CAUSTIC_TAR)))
                        for enemy in _visible(world, ENEMIES)
                        if not enemy.unit_flags & (IMMUNE_TO_PLAYERS | NOT_SELECTABLE)],
            "puddles": [_unit(puddle) for puddle in _visible(world, (PUDDLE,))]}


def _approach(world, obj, action, remaining, available):
    play = world.play

    def position():
        current = play.objs.get(obj.guid)
        return current.position() if available(current) else None

    if math.dist(world.pos, obj.position()) > INTERACTION_RANGE:
        play.walk_to(position, INTERACTION_RANGE, "vojak", [action, str(obj.guid)],
                     timeout=remaining(), abort_fn=lambda: _unavailable(world) or position() is None,
                     fail="return", require_path=True)
    if _unavailable(world):
        return None, "character_unavailable"
    final = position()
    if final is None:
        return None, "target_unavailable"
    if math.dist(world.pos, final) > INTERACTION_RANGE + 0.5:
        return None, "target_unreachable"
    if not remaining():
        return None, "timed_out"
    return final, None


def _start(world, remaining):
    play = world.play
    yang = play.nearest(YANG, ("unit",), pred=_live)
    if yang is None or not yang.npc_flags & GOSSIP:
        return {"status": "start_unavailable"}
    point, error = _approach(world, yang, "start", remaining, lambda obj: _live(obj) and obj.npc_flags & GOSSIP)
    if error:
        return {"status": error}
    world.gossip = None
    play.face(point)
    world.gossip_hello(yang.guid)
    play._wait(lambda: _unavailable(world) or (world.gossip and world.gossip["guid"] == yang.guid),
               min(6.0, remaining()), step=0.1)
    if _unavailable(world):
        return {"status": "character_unavailable"}
    menu = world.gossip
    if not menu or menu["guid"] != yang.guid or menu["text"] != START_TEXT_ID:
        return {"status": "menu_unconfirmed"}
    option = next((row for row in menu["options"] if row["text"] == START_TEXT
                   and not row["coded"] and not row["money"]), None)
    if option is None or not remaining():
        return {"status": "start_option_unavailable"}
    world.gossip_select(option["id"], yang.guid, menu["menu"])

    def started():
        current = play.objs.get(yang.guid)
        return _live(current) and not current.npc_flags & GOSSIP

    play._wait(lambda: _unavailable(world) or started(), remaining(), step=0.1)
    return {"status": "started" if started() else "start_unconfirmed", "yang_guid": str(yang.guid)}


def _pickup(world, target, remaining):
    play = world.play

    def carrying():
        return bool(_auras(world, world.char_guid, CARRYING))

    def candidate():
        return next((obj for obj in _visible(world, (KEG,)) if _can_pickup(obj)
                     and (target is None or target == obj.guid)), None)

    if carrying():
        return {"status": "already_carrying"}
    if target is None and candidate() is None:
        play._wait(lambda: _unavailable(world) or candidate() is not None, remaining(), step=0.15)
    if _unavailable(world):
        return {"status": "character_unavailable"}
    keg = candidate()
    if keg is None:
        return {"status": "keg_unavailable"}
    _, error = _approach(world, keg, "pickup", remaining, _can_pickup)
    if error:
        return {"status": error, "keg_guid": str(keg.guid)}
    world.spellclick(keg.guid)
    play._wait(lambda: _unavailable(world) or carrying(), min(3.0, remaining()), step=0.1)
    return {"status": "picked_up" if carrying() else "pickup_unconfirmed", "keg_guid": str(keg.guid)}


def _throw(world, target, remaining):
    play = world.play
    if not _auras(world, world.char_guid, CARRYING):
        return {"status": "no_keg"}
    if isinstance(target, int):
        enemy = play.objs.get(target)
        if not _live(enemy) or enemy.entry not in ENEMIES:
            return {"status": "enemy_unavailable"}
        target = enemy.position()
    combat = world.combat_log
    after = combat.sequence
    if not remaining():
        return {"status": "timed_out"}
    cast = world.casts.run(world, THROW, None, min(5.0, remaining()), destination=target)
    result = {"cast": cast, "destination": target}
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def receipt():
        return next((row for row in reversed(combat.events) if row["sequence"] > after
                     and row["type"] == "summon" and row["spell_id"] == SUMMON
                     and row["source_guid"] == str(world.char_guid) and row["target_guid"]), None)

    play._wait(lambda: _unavailable(world) or (receipt() and not _auras(world, world.char_guid, CARRYING)),
               min(5.0, remaining()), step=0.1)
    summon = receipt()
    if summon is None or _auras(world, world.char_guid, CARRYING):
        return dict(result, status="throw_unconfirmed", summon=summon)
    return dict(result, status="deployed", puddle_guid=summon["target_guid"], summon=summon)


def _guid(value):
    if not value.isdecimal() or not 0 < int(value) < 1 << 64:
        raise ValueError(_USAGE)
    return int(value)


def execute(world, args):
    arguments = list(args)
    timeout = 25.0
    if arguments and arguments[-1].startswith("timeout="):
        timeout = float(arguments.pop().partition("=")[2])
    if (not arguments or arguments[0] not in ("status", "start", "pickup", "throw")
            or len(arguments) not in ({"status": (1,), "start": (1,), "pickup": (1, 2), "throw": (2,)}[arguments[0]])
            or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(_USAGE)
    action = arguments[0]
    target = None
    if len(arguments) == 2:
        value = arguments[1]
        target = ground_destination(value) if action == "throw" and "," in value else _guid(value)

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

        if action == "start":
            outcome = _start(world, remaining)
        elif action == "pickup":
            outcome = _pickup(world, target, remaining)
        else:
            outcome = _throw(world, target, remaining)
        result = dict(_status(world), **outcome) if world.map_id == MAP_ID and world.pos is not None else outcome
    emit_data(world, "vojak_result", dict(result, action=action, map_id=world.map_id))
