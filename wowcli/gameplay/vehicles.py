"""Build 18414 vehicle observations, boarding, seat changes, and action-bar casts."""

import math
import struct
import time

from wowcli.gameplay import control_bar
from wowcli.gameplay.control_bar import SLOT_COUNT, ControlBar, decode_control_bar
from wowcli.gameplay.spell_costs import POWER_NAMES
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


PET_CAST_FAILED = 0x149B
PLAYER_VEHICLE_ENTER = 0x0277
EJECT_PASSENGER = 0x06E7
REQUEST_SWITCH_SEAT = 0x1143
SET_VEHICLE_RECORD = 0x149F
DISMOUNT = 0x0E3A
SEAT_COUNT = 8
VEHICLE_ACTION_BAR = 0x0800
SEAT_CONTROL = 0x00000800
SEAT_ENTER_EXIT = 0x02000000
SEAT_SWITCH = 0x04000000
SEAT_OVERRIDE = 0x2000 | 0x20000
SEAT_OVERRIDE_B = 0x02 | 0x40 | 0x100 | 0x02000000
SEAT_EJECTABLE_B = 0x20
BOARDING_RANGE = 3.0


def passenger_pose(origin, heading, offset):
    """Project a realm-provided seat offset into world coordinates."""
    x, y, z = origin
    dx, dy, dz, facing = offset
    cos, sin = math.cos(heading), math.sin(heading)
    return (x + dx * cos - dy * sin, y + dy * cos + dx * sin, z + dz), (heading + facing) % math.tau


def _current_bar(play):
    bar = play.control_bar
    return bar if play.vehicle and play.vehicle_guid and bar and bar.owner == play.vehicle_guid else None


def _spell_name(world, spell):
    try:
        record = world.client_catalog.lookup("spell", spell)
    except (OSError, ValueError, struct.error):
        return None
    return record["name"] if record else None


def snapshot(world):
    play = world.play
    guid = play.vehicle_guid if play.vehicle else None
    unit = play.objs.get(guid) if guid is not None else None
    bar = _current_bar(play)
    can_drive = guid is not None and play.vehicle_control_guid == guid
    if not play.vehicle:
        state = "off"
    elif play.vehicle_seat is not None or bar and bar.flags & VEHICLE_ACTION_BAR:
        state = "driver" if can_drive else "passenger"
    else:
        state = "controlling" if can_drive else "boarding"
    return {
        "status": state, "vehicle_guid": str(guid) if guid is not None else None,
        "entry": unit.entry if unit else None, "seat": play.vehicle_seat if guid else None,
        "can_drive": can_drive, "action_bar_received": bar is not None,
        "actions": [{"slot": slot, "spell_id": spell, "name": _spell_name(world, spell)}
                    for slot, (spell, _) in enumerate(bar.buttons if bar else (), 1) if spell],
    }


def state(world, unit_start):
    """Include live unit fields on demand without turning every health tick into a seat change."""
    view = snapshot(world)
    play = world.play
    unit = play.objs.get(play.vehicle_guid) if play.vehicle and play.vehicle_guid else None
    view["vitals"] = None
    if unit is None or unit.kind not in ("unit", "player"):
        return view
    power = unit.fields.get(unit_start + 0x017)
    view["vitals"] = {
        "health": unit.fields.get(unit_start + 0x019), "max_health": unit.fields.get(unit_start + 0x01F),
        "display_power_type": power, "display_resource": POWER_NAMES.get(power),
        "power_slots": [unit.fields.get(unit_start + 0x01A + i) for i in range(5)],
        "max_power_slots": [unit.fields.get(unit_start + 0x020 + i) for i in range(5)],
    }
    return view


def cooldowns(world, args):
    spell = control_bar.cooldown_filter("vehicle-cooldowns", args)
    play = world.play
    guid = play.vehicle_guid if play.vehicle else None
    result = {"vehicle_guid": str(guid) if guid else None, "spell_id": spell,
              "request_sent": False, "cooldowns": None, "estimated_spells": None}
    if not guid:
        return dict(result, status="no_vehicle")
    if _current_bar(play) is None:
        return dict(result, status="no_bar")
    seat = play.vehicle_seat
    result["request_sent"] = True
    bar = control_bar.refresh(world, guid)
    if not play.vehicle or play.vehicle_guid != guid or play.vehicle_seat != seat:
        return dict(result, status="vehicle_changed")
    if bar is None or _current_bar(play) is not bar:
        return dict(result, status="unconfirmed")
    rows = control_bar.active_cooldowns(bar, spell)
    reported = {row["spell_id"] for row in rows}
    timers = play.combat.cooldown_snapshot(guid, spell_id=spell)
    estimates = [row for row in timers["estimated_spells"] if row["spell_id"] not in reported]
    for row in rows + estimates:
        row["name"] = _spell_name(world, row["spell_id"])
    return dict(result, status="ok", cooldowns=rows, estimated_spells=estimates)


def observe_vehicle_record(world, reader, opcode):
    guid = PacketGuid()
    if opcode == SET_VEHICLE_RECORD:
        guid.masks(reader, (5, 7, 2, 1, 4, 0, 3, 6))
        guid.seqs(reader, (5, 7, 4, 6, 2, 1, 3, 0))
        vehicle_id = reader.read_u32()
    else:
        guid.masks(reader, (6, 3, 0, 7, 1, 2, 5, 4))
        guid.seqs(reader, (3, 6, 7, 5, 1, 4, 2, 0))
        vehicle_id = 0
    unit = world.play.objs.get(guid.value())
    if unit is not None and (opcode == SET_VEHICLE_RECORD or unit.kind == "player"):
        unit.vehicle_id = vehicle_id or None


def seat_layout(world, args):
    if len(args) > 1:
        raise ValueError("usage: vehicle-seats [GUID]")
    play = world.play
    self_guid = world.char_guid
    own = play.objs.get(self_guid)
    current = ((play.vehicle_guid, play.vehicle_seat) if play.vehicle and play.vehicle_guid else
               own.seated_transport if own is not None else None)
    if args:
        guid = int(args[0], 0)
        if not 0 < guid < 1 << 64:
            raise ValueError("vehicle GUID is out of range")
    elif current:
        guid = current[0]
    elif own is not None and own.vehicle_id:
        guid = self_guid
    else:
        guid = None

    emit_data(world, "vehicle_seats", _seat_layout(world, guid, current))


def _seat_layout(world, guid, current):
    play = world.play
    self_guid = world.char_guid
    result = {"vehicle_guid": str(guid) if guid else None, "vehicle_id": None, "entry": None,
              "seats": [], "passengers": [], "layout_sources": []}
    unit = play.objs.get(guid)
    if guid is None:
        status = "no_vehicle"
    elif unit is None:
        status = "not_visible"
    else:
        for obj in play.objs.values():
            attachment = current if obj.guid == self_guid else obj.seated_transport
            if attachment and attachment[0] == guid and attachment[1] is not None and 0 <= attachment[1] < SEAT_COUNT:
                result["passengers"].append({"guid": str(obj.guid), "kind": obj.kind,
                                             "seat": attachment[1], "is_self": obj.guid == self_guid})
        result["passengers"].sort(key=lambda row: (row["seat"], int(row["guid"])))
        result.update(vehicle_id=unit.vehicle_id, entry=unit.entry)
        layout = None
        if unit.vehicle_id:
            try:
                layout = world.client_catalog.vehicle_seats(unit.vehicle_id)
            except (OSError, ValueError, struct.error):
                pass
        status = "layout_unavailable"
        if layout is not None:
            rows, result["layout_sources"] = layout
            for row in rows:
                flags, flags_b = row["flags"], row["flags_b"]
                override = None if flags is None or flags_b is None else bool(
                    flags & SEAT_OVERRIDE or flags_b & SEAT_OVERRIDE_B)
                result["seats"].append({"seat": row["seat"], "seat_id": row["seat_id"],
                                        "can_control": None if flags is None else bool(flags & SEAT_CONTROL),
                                        "can_enter_exit": None if flags is None else bool(flags & SEAT_ENTER_EXIT),
                                        "can_switch_from": None if flags is None else bool(flags & SEAT_SWITCH),
                                        "can_eject": None if flags_b is None else bool(flags_b & SEAT_EJECTABLE_B),
                                        "usable_by_override": override})
            status = "ok"
    return dict(result, status=status)


def _board_teammate(world, pack_guid, guid, timeout, combat_flag, args):
    play = world.play
    origin_map = world.map_id
    deadline = time.monotonic() + timeout

    def confirmed():
        return (play.vehicle and play.vehicle_guid == guid
                and play.vehicle_seat is not None and 0 <= play.vehicle_seat < SEAT_COUNT)

    def blocked():
        if world.map_id != origin_map or play.pending_worldport is not None:
            return "map_changed"
        if play.vehicle and play.vehicle_guid is not None:
            return "already_boarded" if confirmed() else "already_seated"
        if guid is None or guid == world.char_guid or guid not in world.group_members.values():
            return "not_a_teammate"
        unit = play.objs.get(guid)
        if unit is None or unit.position() is None:
            return "target_not_visible"
        if unit.kind != "player" or not unit.vehicle_id:
            return "target_not_a_vehicle"
        if play.is_dead() or play.flight.airborne or play.on_taxi():
            return "character_unavailable"
        own = play.me()
        if own is not None and own.unit_flags & combat_flag:
            return "in_combat"
        return None

    if (status := blocked()) is not None:
        return status

    def destination():
        return play.objs[guid].position() if blocked() is None else None

    if math.dist(world.pos, destination()) > BOARDING_RANGE:
        outcome = play.walk_to(destination, BOARDING_RANGE, "vehicle-board", args, timeout=timeout,
                               stuck_s=min(timeout, 10.0), fail="return", require_path=True)
        if (status := blocked()) is not None:
            return status
        if outcome != "ok":
            return "timed_out" if time.monotonic() >= deadline else "approach_failed"
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return "timed_out"
    if math.dist(world.pos, destination()) > 5.0:
        return "out_of_range"
    body = pack_guid(guid, (5, 7, 3, 0, 2, 4, 6, 1), (5, 3, 1, 2, 7, 0, 6, 4))
    world.send_packet(PLAYER_VEHICLE_ENTER, body)
    return "boarded" if play._wait(confirmed, remaining) else "timed_out"


def board_player(world, pack_guid, combat_flag, args):
    usage = "usage: vehicle-board NAME|GUID [timeout=SECONDS]"
    if not 1 <= len(args) <= 2 or len(args) == 2 and not args[1].startswith("timeout="):
        raise ValueError(usage)
    timeout = float(args[1].split("=", 1)[1]) if len(args) == 2 else 15.0
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("vehicle boarding timeout must be a positive finite number")
    guid = world.resolve_target(args[0])
    status = _board_teammate(world, pack_guid, guid, timeout, combat_flag, args)
    emit_data(world, "vehicle_board_result", {"status": status, "target": args[0],
              "target_guid": str(guid) if guid else None, "vehicle": snapshot(world)})


def _eject(world, pack_guid, guid, confirm):
    play = world.play
    host = play.objs.get(world.char_guid)
    result = {"target_guid": str(guid) if guid else None, "request_sent": False}
    if host is None or not host.vehicle_id:
        return dict(result, status="not_host")
    rider = play.objs.get(guid)
    if (rider is None or rider is host or rider.kind not in {"unit", "player"}
            or not rider.seated_transport or rider.seated_transport[0] != host.guid):
        return dict(result, status="not_passenger")

    layout = _seat_layout(world, host.guid, None)
    index = rider.seated_transport[1]
    seat = next((row for row in layout["seats"] if row["seat"] == index), None)
    result.update(vehicle_id=host.vehicle_id, seat=index, kind=rider.kind, entry=rider.entry)
    if seat is None or seat["can_eject"] is None:
        return dict(result, status="layout_unavailable")
    if not seat["can_eject"]:
        return dict(result, status="not_ejectable")
    if not confirm:
        return dict(result, status="preview", command=f"vehicle-eject {guid} confirm=1")

    # Disappearance alone is inconclusive. A vendor can despawn immediately
    # after an exit spline, so keep the observed rider for the exit check.
    def left():
        return (play.objs.get(host.guid) is host and host.vehicle_id == result["vehicle_id"]
                and rider.seated_transport is None)

    payload = pack_guid(guid, (4, 2, 1, 6, 5, 0, 7, 3), (2, 7, 0, 6, 4, 3, 5, 1))
    world.send_packet(EJECT_PASSENGER, payload)
    return dict(result, request_sent=True, status="ejected" if play._wait(left, 4.0) else "unconfirmed")


def eject_passenger(world, pack_guid, pos, options):
    if len(pos) != 1 or options not in ({}, {"confirm": "1"}):
        raise ValueError("usage: vehicle-eject NAME|GUID [confirm=1]")
    guid = world.resolve_target(pos[0])
    result = _eject(world, pack_guid, guid, bool(options))
    emit_data(world, "vehicle_eject_result", dict(result, target=pos[0]))


def _relative_seat(world, guid, previous, direction):
    layout = _seat_layout(world, guid, (guid, previous))
    if layout["status"] != "ok":
        return None, layout["status"]
    seats = {row["seat"]: row for row in layout["seats"]}
    if previous not in seats or seats[previous]["can_switch_from"] is None:
        return None, "layout_unavailable"
    if not seats[previous]["can_switch_from"]:
        return None, "cannot_switch"

    occupied = {row["seat"] for row in layout["passengers"]}
    step = 1 if direction == "next" else -1
    for offset in range(1, SEAT_COUNT):
        index = (previous + step * offset) % SEAT_COUNT
        if index not in seats or index in occupied:
            continue
        if seats[index]["can_enter_exit"] is None:
            return None, "layout_unavailable"
        if seats[index]["can_enter_exit"] or seats[index]["usable_by_override"]:
            return index, None
    return None, "no_open_seat"


def switch_seat(world, pack_guid, args):
    usage = "usage: vehicle-seat SEAT|next|prev [timeout=SECONDS]"
    if not 1 <= len(args) <= 2 or len(args) == 2 and not args[1].startswith("timeout="):
        raise ValueError(usage)
    direction = args[0] if args[0] in {"next", "prev"} else None
    try:
        seat = None if direction else int(args[0])
        timeout = float(args[1].split("=", 1)[1]) if len(args) == 2 else 4.0
    except ValueError:
        raise ValueError(usage) from None
    if seat is not None and not 0 <= seat < SEAT_COUNT:
        raise ValueError("vehicle seat must be between 0 and 7")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("vehicle seat timeout must be a positive finite number")

    play = world.play
    guid = play.vehicle_guid
    previous = play.vehicle_seat
    status = None
    if not play.vehicle or guid is None or previous is None:
        status = "not_seated"
    elif previous == seat:
        status = "already_in_seat"
    elif direction:
        # This realm handles an explicit seat index, but drops NEXT/PREV requests.
        seat, status = _relative_seat(world, guid, previous, direction)
    if status is None:
        body = bytes((seat,)) + pack_guid(guid, (7, 3, 0, 1, 6, 4, 5, 2), (5, 0, 2, 3, 7, 4, 6, 1))
        world.send_packet(REQUEST_SWITCH_SEAT, body)
        confirmed = play._wait(lambda: play.vehicle and play.vehicle_guid == guid and play.vehicle_seat == seat,
                              timeout)
        if confirmed:
            status = "switched"
        elif not play.vehicle or play.vehicle_guid != guid:
            status = "vehicle_changed"
        else:
            status = "timed_out"
    result = {"status": status, "requested_seat": seat, "previous_seat": previous, "vehicle": snapshot(world)}
    if direction:
        result["direction"] = direction
    emit_data(world, "vehicle_seat_result", result)


def current_cast_target(play, options, destination_only):
    """Explicitly aim a unit spell at this vehicle, independent of selection."""
    if destination_only:
        raise ValueError("target=vehicle requires a unit spell, use at=X,Y,Z for a ground spell")
    conflicts = {"aim", "speed", "at", "ground", "cluster", "beyond", "fresh", "optional"} & options.keys()
    if conflicts:
        raise ValueError("target=vehicle cannot be combined with " + ", ".join(sorted(conflicts)))
    if not play.vehicle or not play.vehicle_guid:
        raise ValueError("no active vehicle or controlled unit")
    return play.vehicle_guid


def resolve_spell(play, token):
    if not play.vehicle or not play.vehicle_guid:
        raise ValueError("no active vehicle or controlled unit")
    number = int(token)
    if not 0 < number <= 0xFFFFFFFF:
        raise ValueError("vehicle spell ID is out of range")
    if number > SLOT_COUNT:
        return number, None
    bar = _current_bar(play)
    if bar is None:
        raise ValueError("the control action bar for this vehicle has not arrived")
    spell = bar.buttons[number - 1][0]
    if not spell:
        raise ValueError("the vehicle action slot is empty")
    return spell, number


def cast(world, spell, slot, vehicle_guid, target, *, destination, elevation, speed, timeout, caster_guid=None):
    if not world.play.vehicle or world.play.vehicle_guid != vehicle_guid:
        raise ValueError("the vehicle changed before the cast")
    with world.casts.expect(spell=spell, caster_guid=caster_guid or vehicle_guid) as sequence:
        world.cast(spell, target, dest=destination, elevation=elevation, speed=speed, sequence=sequence)
        world.play._wait(lambda: world.casts.result is not None, timeout)
        result = world.casts.result or {"spell_id": spell, "cast_sequence": sequence, "status": "timed_out"}
    result = dict(result, vehicle_guid=str(vehicle_guid), slot=slot)
    emit_data(world, "vehicle_cast_result", result)
    return result
