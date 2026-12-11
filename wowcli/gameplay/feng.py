"""Use the Spirit Crystals during Feng the Accursed in Mogu'shan Vaults."""

import math
import time

from wowcli.gameplay import spell_areas
from wowcli.session import emit_data


MAP_ID, FENG = 1008, 60009
BARRIER_BUTTON, SHROUD_BUTTON = 115811, 115972
BARRIER, SHROUD, PROTECTION = 115817, 115911, 115856
_CRYSTALS = {"barrier": (211626, BARRIER_BUTTON), "reversal": (211628, SHROUD_BUTTON)}
# The grant aura publishes which temporary spell the server has unlocked.
_COPIES = {
    118300: ("epicenter", 116936, 116040, False),
    118302: ("lightning_fists", 115730, 116374, True),
    118304: ("arcane_resonance", 118194, 116417, False),
    118305: ("arcane_velocity", 116938, None, False),
    118307: ("wildfire_spark", 116922, 116784, False),
    118308: ("flaming_spear", 118197, 116942, True),
    132296: ("shadowburn", 132292, 131792, True),
    132297: ("lightning_lash", 132293, 131788, True),
    132298: ("arcane_shock", 132294, 131790, True),
}
_PHASES = {115743: "fist", 115740: "spear", 115742: "staff", 115741: "shield"}
_UNUSABLE = 0x00000004 | 0x00000010  # GO_FLAG_INTERACT_COND | GO_FLAG_NOT_SELECTABLE
_IN_COMBAT = 0x00080000
_INTERACTION_RANGE = 3.3
_USAGE = "usage: feng status | claim barrier|reversal | barrier | shroud GUID | reflect [GUID] [timeout=SECONDS]"


def _auras(world, guid):
    return {row["spell_id"]: row for _, row in world.play.combat.auras.get(guid, {}).values()}


def _copy(auras):
    return next(((aura, *_COPIES[aura]) for aura in _COPIES if aura in auras), None)


def _boss(world):
    return world.play.nearest(FENG, ("unit",), pred=lambda obj: obj.position() is not None)


def _crystal(world, entry):
    return world.play.nearest(entry, ("go",), pred=lambda obj: obj.position() is not None)


def _barriers(world):
    return {str(obj.guid): obj.position() for obj in world.play.objs.values()
            if obj.kind == "area-trigger" and obj.u32(spell_areas.SPELL_ID) == BARRIER
            and obj.u64(spell_areas.CASTER) == world.char_guid and obj.position() is not None}


def _group(world):
    return {world.char_guid, *world.group_members.values()}


def _status(world, flags_field):
    boss = _boss(world)
    feng = None
    if boss is not None:
        auras = _auras(world, boss.guid)
        phase = next((name for spell, name in _PHASES.items() if spell in auras), None)
        feng = {"guid": str(boss.guid), "position": boss.position(), "health": boss.health,
                "max_health": boss.max_health, "in_combat": bool(boss.unit_flags & _IN_COMBAT), "phase": phase}
    crystals = {}
    for name, (entry, _) in _CRYSTALS.items():
        obj = _crystal(world, entry)
        crystals[name] = {"guid": str(obj.guid), "position": obj.position(),
                          "selectable": not bool(obj.u32(flags_field) & _UNUSABLE),
                          "distance": round(math.dist(world.pos, obj.position()), 2)} if obj else None
    allies = []
    for guid in sorted(_group(world)):
        obj = world.play.objs.get(guid)
        point = world.pos if guid == world.char_guid else obj.position() if obj else None
        if point is None:
            continue
        auras = _auras(world, guid)
        allies.append({"guid": str(guid), "position": point,
                       "distance": round(math.dist(world.pos, point), 2),
                       "reversible": [name for name, _, debuff, _ in _COPIES.values() if debuff in auras],
                       "shrouded": SHROUD in auras, "protected": PROTECTION in auras})
    own = _auras(world, world.char_guid)
    copied = _copy(own)
    reversal = {"name": copied[1], "spell_id": copied[2], "needs_enemy": copied[4]} if copied else None
    return {"boss": feng, "crystals": crystals, "allies": allies,
            "shroud_ready": SHROUD_BUTTON in own, "barrier_ready": BARRIER_BUTTON in own,
            "copied": reversal, "barriers": [{"guid": guid, "position": point}
                                             for guid, point in _barriers(world).items()]}


def _available(world):
    play = world.play
    return (world.map_id == MAP_ID and world.pos is not None and play.pending_worldport is None
            and not (play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()))


def _claim(world, name, flags_field, remaining):
    play = world.play
    entry, granted = _CRYSTALS[name]
    if granted in _auras(world, world.char_guid) or name == "reversal" and _copy(_auras(world, world.char_guid)):
        return {"status": "already_claimed", "crystal": name}
    obj = _crystal(world, entry)
    if obj is None:
        return {"status": "crystal_unavailable", "crystal": name}
    result = {"crystal": name, "crystal_guid": str(obj.guid)}

    def position():
        current = play.objs.get(obj.guid)
        return current.position() if current is not None and not current.u32(flags_field) & _UNUSABLE else None

    point = position()
    if point is None:
        return dict(result, status="crystal_unavailable")
    if math.dist(world.pos, point) > _INTERACTION_RANGE:
        play.walk_to(position, _INTERACTION_RANGE, "feng", ["claim", name], timeout=remaining(),
                     abort_fn=lambda: not _available(world) or position() is None, fail="return", require_path=True)
    if not _available(world):
        return dict(result, status="character_unavailable")
    point = position()
    if point is None:
        return dict(result, status="crystal_unavailable")
    if math.dist(world.pos, point) > _INTERACTION_RANGE + 0.5:
        return dict(result, status="crystal_unreachable")
    if not remaining():
        return dict(result, status="timed_out")
    world.gameobject_use(obj.guid)
    play._wait(lambda: not _available(world) or granted in _auras(world, world.char_guid),
               min(5.0, remaining()), step=0.1)
    return dict(result, status="claimed" if granted in _auras(world, world.char_guid) else "claim_unconfirmed")


def _barrier(world, remaining):
    if BARRIER_BUTTON not in _auras(world, world.char_guid):
        return {"status": "barrier_unavailable"}
    old = set(_barriers(world))
    cast = world.casts.run(world, BARRIER, None, min(8.0, remaining()))
    if cast["status"] != "executed":
        return {"status": cast["status"], "cast": cast}

    def new_barriers():
        return sorted(set(_barriers(world)) - old)

    world.play._wait(lambda: not _available(world) or (new_barriers() and PROTECTION in _auras(world, world.char_guid)),
                     min(2.0, remaining()), step=0.1)
    areas = new_barriers()
    return {"status": "deployed" if areas else "barrier_unconfirmed", "cast": cast, "new_barriers": areas}


def _shroud(world, guid, remaining):
    if SHROUD_BUTTON not in _auras(world, world.char_guid):
        return {"status": "shroud_unavailable"}
    target = world.play.objs.get(guid)
    if guid not in _group(world) or target is None or not target.alive() or target.position() is None:
        return {"status": "ally_unavailable"}
    world.play.face(world.pos if guid == world.char_guid else target.position())
    cast = world.casts.run(world, SHROUD, guid, min(8.0, remaining()))
    result = {"cast": cast, "ally_guid": str(guid)}
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def applied():
        aura = _auras(world, guid).get(SHROUD)
        return aura is not None and aura["caster_guid"] == str(world.char_guid)

    world.play._wait(lambda: not _available(world) or _copy(_auras(world, world.char_guid)) is not None,
                     min(2.0, remaining()), step=0.1)
    if _copy(_auras(world, world.char_guid)):
        status = "copied"
    else:
        status = "shrouded" if applied() else "shroud_unconfirmed"
    return dict(result, status=status)


def _reflect(world, guid, remaining):
    copied = _copy(_auras(world, world.char_guid))
    if copied is None:
        return {"status": "reversal_unavailable"}
    _, name, spell, _, needs_enemy = copied
    if needs_enemy:
        target = _boss(world) if guid is None else world.play.objs.get(guid)
        if target is None or target.kind != "unit" or not target.alive() or not target.attackable() or target.position() is None:
            return {"status": "enemy_unavailable"}
        world.play.face(target.position())
        guid = target.guid
    elif guid is not None:
        return {"status": "target_not_required"}
    cast = world.casts.run(world, spell, guid, min(8.0, remaining()))
    return {"status": "reflected" if cast["status"] == "executed" else cast["status"],
            "spell_name": name, "cast": cast}


def _guid(raw):
    if not raw.isdecimal() or not 0 < int(raw) < 1 << 64:
        raise ValueError(_USAGE)
    return int(raw)


def execute(world, arguments, flags_field):
    args = list(arguments)
    timeout = 20.0
    if args and args[-1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
    if not args or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(_USAGE)
    action = args[0]
    target = args[1] if len(args) == 2 else None
    valid = (action in ("status", "barrier") and len(args) == 1
             or action == "claim" and target in _CRYSTALS
             or action == "shroud" and target is not None
             or action == "reflect" and len(args) <= 2)
    if not valid:
        raise ValueError(_USAGE)
    if action in ("shroud", "reflect") and target is not None:
        target = _guid(target)

    if world.map_id != MAP_ID:
        result = {"status": "outside_instance"}
    elif world.pos is None or world.play.pending_worldport is not None:
        result = {"status": "character_unavailable"}
    elif action == "status":
        result = dict(_status(world, flags_field), status="inside")
    elif not _available(world):
        result = {"status": "character_unavailable"}
    else:
        deadline = time.monotonic() + timeout

        def remaining():
            return max(0.0, deadline - time.monotonic())

        if action == "claim":
            outcome = _claim(world, target, flags_field, remaining)
        elif action == "barrier":
            outcome = _barrier(world, remaining)
        elif action == "shroud":
            outcome = _shroud(world, target, remaining)
        else:
            outcome = _reflect(world, target, remaining)
        result = dict(_status(world, flags_field), **outcome) if world.map_id == MAP_ID and world.pos is not None else outcome
    emit_data(world, "feng_result", dict(result, action=action, map_id=world.map_id))
