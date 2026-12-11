"""Use Murozond's Hourglass of Time and observe the server's rewind."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 938
MUROZOND, HOURGLASS = 54432, 209249
SANDS, TEMPORAL_BLAST, DISTORTION_BOMB = 102668, 102381, 101984
ALTERNATE_POWER = 10
UNUSABLE = 0x00000004 | 0x00000010  # GO_FLAG_INTERACT_COND | GO_FLAG_NOT_SELECTABLE
DYN_CASTER, DYN_SPELL = 0x008, 0x00B
INTERACT_RANGE = 3.3
_USAGE = "usage: murozond status | rewind [timeout=SECONDS]"


def _aura(world, spell):
    return next(((seen_at, row) for seen_at, row in world.play.combat.auras.get(world.char_guid, {}).values()
                 if row["spell_id"] == spell), None)


def _charges(world):
    aura = _aura(world, SANDS)
    combat = world.play.combat
    seen_at = combat.power_seen_at.get(world.char_guid, {}).get(ALTERNATE_POWER, 0.0)
    if aura is None or seen_at < aura[0]:
        return None
    value = combat.power.get(world.char_guid, {}).get(ALTERNATE_POWER)
    return value if value is not None and 0 <= value <= 5 else None


def _boss(world):
    return world.play.nearest(MUROZOND, ("unit",), pred=lambda obj: obj.position() is not None)


def _glass(world):
    return world.play.nearest(HOURGLASS, ("go",), pred=lambda obj: obj.position() is not None)


def _bombs(world, boss):
    if boss is None:
        return {}
    return {str(obj.guid): obj.position() for obj in world.play.objs.values()
            if obj.kind == "dynobj" and obj.u32(DYN_SPELL) == DISTORTION_BOMB and obj.u64(DYN_CASTER) == boss.guid
            and obj.position() is not None}


def _vitals(world):
    player = world.play.objs.get(world.char_guid)
    blast = _aura(world, TEMPORAL_BLAST)
    return {"health": player.health if player is not None else None,
            "max_health": player.max_health if player is not None else None,
            "temporal_blast_stacks": blast[1]["stacks_or_charges"] if blast else 0}


def _available(world):
    play = world.play
    return (world.map_id == MAP_ID and world.pos is not None and play.pending_worldport is None
            and not (play.is_dead() or play.vehicle or play.flight.airborne or world.on_transport or play.on_taxi()))


def _status(world, flags_field):
    boss = _boss(world)
    glass = _glass(world)
    return {"active": _aura(world, SANDS) is not None, "charges": _charges(world),
            "boss": {"guid": str(boss.guid), "position": boss.position(), "health": boss.health} if boss else None,
            "hourglass": {"guid": str(glass.guid), "position": glass.position(),
                          "selectable": not bool(glass.u32(flags_field) & UNUSABLE),
                          "distance": round(math.dist(world.pos, glass.position()), 2)} if glass else None,
            "bombs": [{"guid": guid, "position": pos} for guid, pos in _bombs(world, boss).items()],
            "player": _vitals(world)}


def _rewind(world, flags_field, remaining):
    play = world.play
    if _aura(world, SANDS) is None:
        return {"status": "encounter_inactive"}
    if _charges(world) == 0:
        return {"status": "no_charges"}
    glass = _glass(world)
    if glass is None or glass.u32(flags_field) & UNUSABLE:
        return {"status": "hourglass_unavailable"}

    def position():
        obj = play.objs.get(glass.guid)
        return obj.position() if obj is not None and not obj.u32(flags_field) & UNUSABLE else None

    def interrupted():
        return not _available(world) or _aura(world, SANDS) is None or _charges(world) == 0

    if math.dist(world.pos, glass.position()) > INTERACT_RANGE:
        play.walk_to(position, INTERACT_RANGE, "murozond", ["rewind"], timeout=remaining(),
                     abort_fn=interrupted, fail="return", require_path=True)
    if not _available(world):
        return {"status": "character_unavailable"}
    if _aura(world, SANDS) is None:
        return {"status": "encounter_inactive"}
    before = _charges(world)
    if before == 0:
        return {"status": "no_charges"}
    point = position()
    if point is None:
        return {"status": "hourglass_unavailable"}
    if math.dist(world.pos, point) > INTERACT_RANGE + 0.5:
        return {"status": "hourglass_unreachable"}
    if not remaining():
        return {"status": "timed_out"}

    previous_vitals = _vitals(world)
    previous_bombs = _bombs(world, _boss(world))
    requested_at = time.monotonic()
    world.gameobject_use(glass.guid, report=True)

    def rewind_observed():
        charges = _charges(world)
        seen_at = play.combat.power_seen_at.get(world.char_guid, {}).get(ALTERNATE_POWER, 0.0)
        return (charges is not None and seen_at >= requested_at and charges < (before if before is not None else 5))

    play._wait(lambda: not _available(world) or _aura(world, SANDS) is None or rewind_observed(),
               min(6.0, remaining()), step=0.1)
    observed = rewind_observed()
    if observed:
        world.pump(min(0.5, remaining()))
    still_visible = play.objs
    return {"status": "rewind_observed" if observed else "rewind_unconfirmed", "hourglass_guid": str(glass.guid),
            "charges_before": before, "charges_after": _charges(world), "player_before": previous_vitals,
            "bombs_removed": [guid for guid in previous_bombs if int(guid) not in still_visible] if observed else []}


def execute(world, arguments, flags_field):
    args = list(arguments)
    timeout = 20.0
    if len(args) == 2 and args[0] == "rewind" and args[1].startswith("timeout="):
        timeout = float(args.pop().partition("=")[2])
    if args not in (["status"], ["rewind"]) or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(_USAGE)
    action = args[0]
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
        outcome = _rewind(world, flags_field, lambda: max(0.0, deadline - time.monotonic()))
        result = dict(_status(world, flags_field), **outcome) if world.map_id == MAP_ID and world.pos is not None else outcome
    emit_data(world, "murozond_result", dict(result, action=action, map_id=world.map_id))
