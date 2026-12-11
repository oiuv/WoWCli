"""Collect Ji-Kun feathers and activate the realm's temporary flight spell."""

import math
import time

from wowcli.session import emit_data


MAP_ID = 1098
ENCOUNTER_FEATHER, OUTRO_FEATHER = 216453, 218543
ENCOUNTER_WINGS, OUTRO_WINGS = 134339, 140014
ENCOUNTER_FLIGHT, OUTRO_FLIGHT = 133755, 140013
LESSON_OF_ICARUS = 140571
INTERACTION_RANGE = 3.0
GO_UNAVAILABLE = 0x01 | 0x10  # IN_USE or NOT_SELECTABLE.
_USAGE = "usage: jikun-wings status | collect [GUID] [timeout=SECONDS] | activate [timeout=SECONDS]"


def _auras(world):
    return {row["spell_id"]: row for row in world.play.combat.snapshot(world.char_guid)["auras"]}


def active_flight(world):
    if world.map_id != MAP_ID:
        return None
    auras = world.play.combat.auras.get(world.char_guid, {})
    return next((row["spell_id"] for _, row in auras.values()
                 if row["spell_id"] in (ENCOUNTER_FLIGHT, OUTRO_FLIGHT)), None)


def _feathers(world, flags):
    rows = []
    for entry in (ENCOUNTER_FEATHER, OUTRO_FEATHER):
        for obj in world.play.objects_of(entry, ("go",)):
            point = obj.position()
            if point is not None:
                rows.append((math.dist(world.pos, point), obj.guid, obj))
    return [obj for _, _, obj in sorted(rows) if not obj.u32(flags) & GO_UNAVAILABLE]


def _status(world, flags):
    auras = _auras(world)
    wings = auras.get(ENCOUNTER_WINGS) or auras.get(OUTRO_WINGS)
    return {
        "wings_spell_id": wings["spell_id"] if wings else None,
        "charges": auras[ENCOUNTER_WINGS]["stacks_or_charges"] if ENCOUNTER_WINGS in auras else None,
        "lesson_of_icarus": LESSON_OF_ICARUS in auras,
        "flight_spell_id": active_flight(world),
        "flight_authorized": world.play.flight.authorized,
        "airborne": world.play.flight.airborne,
        "feathers": [{"guid": str(obj.guid), "entry": obj.entry, "position": obj.position()}
                     for obj in _feathers(world, flags)],
    }


def _collect(world, flags, guid, remaining):
    play = world.play
    auras = _auras(world)
    if ENCOUNTER_WINGS in auras or OUTRO_WINGS in auras:
        return {"status": "already_collected"}
    choices = [obj for obj in _feathers(world, flags) if guid is None or obj.guid == guid]
    feather = next((obj for obj in choices if obj.entry != ENCOUNTER_FEATHER or LESSON_OF_ICARUS not in auras), None)
    if feather is None:
        return {"status": "lesson_of_icarus" if choices else "feather_unavailable"}

    def destination():
        obj = play.objs.get(feather.guid)
        return obj.position() if obj is not None and not obj.u32(flags) & GO_UNAVAILABLE else None

    feather_info = {"guid": str(feather.guid), "entry": feather.entry}
    if math.dist(world.pos, feather.position()) > INTERACTION_RANGE:
        reached = play.walk_to(destination, INTERACTION_RANGE, "jikun-wings", ["collect", str(feather.guid)],
                               timeout=remaining(), abort_fn=lambda: world.map_id != MAP_ID or play.is_dead()
                               or play.pending_worldport is not None or not remaining(),
                               fail="return", require_path=True)
        if world.map_id != MAP_ID or not play.flight.available(world):
            return {"status": "character_unavailable", "feather": feather_info}
        if not remaining():
            return {"status": "timed_out", "feather": feather_info}
        if reached != "ok":
            status = "feather_unavailable" if destination() is None else "feather_unreachable"
            return {"status": status, "feather": feather_info}

    point = destination()
    if point is None or math.dist(world.pos, point) > INTERACTION_RANGE + 0.5:
        return {"status": "feather_unavailable", "feather": feather_info}
    if not remaining():
        return {"status": "timed_out", "feather": feather_info}
    spell = ENCOUNTER_WINGS if feather.entry == ENCOUNTER_FEATHER else OUTRO_WINGS
    world.gameobject_use(feather.guid)
    confirmed = play._wait(lambda: spell in _auras(world), remaining())
    return {"status": "collected" if confirmed else "pickup_unconfirmed", "feather": feather_info}


def _activate(world, remaining):
    play = world.play
    if play.flight.authorized and active_flight(world):
        return {"status": "already_active"}
    auras = _auras(world)
    encounter = auras.get(ENCOUNTER_WINGS)
    charges = encounter["stacks_or_charges"] if encounter else 0
    if charges:
        spell = ENCOUNTER_FLIGHT
    elif OUTRO_WINGS in auras:
        spell = OUTRO_FLIGHT
    else:
        return {"status": "wings_unavailable"}
    cooldown = play.combat.blocking_cooldown(world.char_guid, spell_id=spell)
    if cooldown is not None:
        return {"status": "cooldown", "cooldown": cooldown, "requested_spell_id": spell}
    cast = world.casts.run(world, spell, None, remaining())
    if cast["status"] != "executed":
        return {"status": cast["status"], "cast": cast}

    def confirmed():
        current = _auras(world).get(ENCOUNTER_WINGS)
        return (play.flight.authorized and active_flight(world) == spell
                and (not charges or (current["stacks_or_charges"] if current else 0) < charges))

    success = confirmed() or (remaining() and play._wait(confirmed, remaining()))
    return {"status": "activated" if success else "flight_unconfirmed", "cast": cast}


def execute(world, args, go_flags):
    arguments = list(args)
    timeout = 12.0
    if arguments and arguments[-1].startswith("timeout="):
        timeout = float(arguments.pop().partition("=")[2])
    if (not arguments or len(arguments) > 2 or arguments[0] not in ("status", "collect", "activate")
            or (len(arguments) == 2 and (arguments[0] != "collect" or not arguments[1].isdecimal()
                                         or not 0 < int(arguments[1]) < 1 << 64))
            or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(_USAGE)
    action = arguments[0]
    if world.map_id != MAP_ID or world.pos is None:
        result = {"status": "wrong_map"}
    elif action == "status":
        result = dict(_status(world, go_flags), status="inside")
    elif not world.play.flight.available(world) or world.play.flight.airborne:
        result = dict(_status(world, go_flags), status="character_unavailable")
    else:
        deadline = time.monotonic() + timeout

        def remaining():
            return max(0.0, deadline - time.monotonic())

        guid = int(arguments[1]) if len(arguments) == 2 else None
        outcome = _collect(world, go_flags, guid, remaining) if action == "collect" else _activate(world, remaining)
        result = dict(_status(world, go_flags), **outcome)
    emit_data(world, "jikun_wings_result", dict(result, action=action, map_id=world.map_id))
