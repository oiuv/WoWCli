"""Issue and observe combat pet orders independently of player movement."""

import math
import struct
import time

from wowcli.gameplay import targeting
from wowcli.gameplay.casting import ground_destination
from wowcli.gameplay.pets import actions
from wowcli.packet import BitWriter


ATTACK = 0x07000002
ABANDON = 0x07000003
MOVE_TO = 0x07000004  # ACT_COMMAND | COMMAND_MOVE_TO
MAP_LIMIT = 64 * (1600 / 3) / 2 - .5  # GridDefines.h, IsValidMapCoord
ARRIVAL_YARDS = 1.5


def action_packet(pet, action, target, pos):
    """CMSG_PET_ACTION interleaves the two GUIDs and sends coordinates in Y, Z, X order."""
    pb, tb = int(pet).to_bytes(8, "little"), int(target).to_bytes(8, "little")
    bw = BitWriter()
    for which, idx in (("p", 1), ("p", 0), ("p", 6), ("p", 7), ("p", 5), ("t", 7), ("p", 2), ("p", 3), ("t", 6),
                       ("t", 3), ("t", 0), ("t", 2), ("t", 5), ("p", 4), ("t", 4), ("t", 1)):
        bw.bit((pb if which == "p" else tb)[idx] != 0)
    body = bytearray(struct.pack("<Ifff", int(action), float(pos[1]), float(pos[2]), float(pos[0])) + bw.flush())
    for which, idx in (("p", 7), ("p", 6), ("p", 1), ("p", 2), ("p", 5), ("p", 4), ("t", 5), ("p", 3), ("t", 0),
                       ("t", 1), ("t", 7), ("t", 4), ("t", 6), ("t", 2), ("t", 3), ("p", 0)):
        b = (pb if which == "p" else tb)[idx]
        if b:
            body.append(b ^ 1)
    return bytes(body)


def visible_target(world, arg):
    if not arg.startswith("target="):
        return targeting.visible_unit(world, arg)
    entry = int(arg[7:])
    if not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("expected a positive creature entry")
    unit = world.play.nearest(entry, ("unit",), lambda obj: obj.alive())
    if not unit:
        raise ValueError("no living creature of that entry is visible")
    return unit


def attack(world, args, target_field):
    timeout = 8.
    if args and args[-1].startswith("timeout="):
        timeout = float(args[-1][8:])
        args = args[:-1]
    if len(args) != 1 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("usage: pet-attack-confirm NAME_OR_GUID|target=ENTRY [timeout=SECONDS]")
    target = visible_target(world, args[0])
    play = world.play
    guid = play.controlled_guid()
    result = {"pet_guid": str(guid) if guid else None, "target_guid": str(target.guid), "request_sent": False}
    if not guid:
        return dict(result, status="no_pet")
    if play.vehicle or play.controlled_guid() != guid:
        return dict(result, status="not_controlled")
    pet = play.objs.get(guid)
    if pet is None or pet.kind != "unit" or not pet.alive():
        return dict(result, status="not_active")
    if target.guid in (guid, world.char_guid) or not target.attackable():
        return dict(result, status="invalid_target")
    if not target.alive():
        return dict(result, status="dead_target")

    log = world.combat_log
    sequence = log.sequence
    previous = play.melee.latest.get(guid)
    if not (previous and previous.active and previous.target == target.guid):
        play.pet_action(guid, ATTACK, target.guid)
        result["request_sent"] = True

    def observed():
        nonlocal sequence
        for row in reversed(log.events):
            if row["sequence"] <= sequence:
                break
            if (row["type"] == "damage" and row.get("method") in ("melee", "spell")
                    and row["source_guid"] == str(guid) and row["target_guid"] == str(target.guid)):
                result.update(status="hit" if row["amount"] > 0 else "no_damage", damage=row)
                return True
        sequence = log.sequence
        if play.vehicle or play.controlled_guid() != guid or play.objs.get(guid) is not pet or not pet.alive():
            result.update(status="control_lost")
            return True
        if play.objs.get(target.guid) is not target:
            result.update(status="left_view")
            return True
        swing = play.melee.latest.get(guid)
        if swing and swing is not previous and not swing.active and swing.target == target.guid:
            result.update(status="stopped", target_dead=swing.target_dead)
            return True
        return False

    if not play._wait(observed, timeout, step=.05):
        result.update(status="unconfirmed")
    current = pet.u64(target_field) if play.objs.get(guid) is pet else 0
    return dict(result, observed_target_guid=str(current) if current else None)


def _destination(world, args):
    timeout = 10.
    if args and args[-1].startswith("timeout="):
        timeout = float(args[-1][8:])
        args = args[:-1]
    if len(args) != 1 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("usage: pet-move X,Y,Z|NAME_OR_GUID [timeout=SECONDS]")
    target = None
    if "," in args[0]:
        point = ground_destination(args[0])
    else:
        unit = targeting.visible_unit(world, args[0])
        target = str(unit.guid)
        point = world.pos if unit.guid == world.char_guid else unit.position()
    if point is None or not all(abs(value) <= MAP_LIMIT for value in point):
        raise ValueError("expected a visible location within the current map")
    return point, target, timeout


def move(world, fields, args):
    destination, target, timeout = _destination(world, args)
    play = world.play
    pet = world.hunter_pets.active(world, fields)
    info = {"pet_guid": pet.get("guid"), "destination": destination, "reference_guid": target,
            "request_sent": False}
    if pet["status"] != "active":
        return dict(info, status="no_pet" if pet["status"] == "none" else "unconfirmed")
    guid = int(pet["guid"])
    if play.vehicle or play.controlled_guid() != guid:
        return dict(info, status="not_controlled")
    if not pet["alive"]:
        return dict(info, status="not_active")
    end = time.monotonic() + timeout
    play.pet_action(guid, MOVE_TO, pos=destination)
    # A matching command state confirms the order. The movement spline
    # tells us separately whether the pet reached the requested point.
    status, _, bar = actions.refresh(world, fields, timeout=min(4., timeout))
    info.update(request_sent=True, refresh_status=status, control=actions.control_state(bar))

    def observe():
        unit = play.objs.get(guid)
        if play.vehicle or play.controlled_guid() != guid or not unit or not unit.alive():
            info.update(status="control_lost", position=None, distance=None)
            return True
        position = unit.position()
        distance = math.dist(position, destination) if position else None
        info.update(position=position, distance=round(distance, 3) if distance is not None else None,
                    position_source="spline" if unit.spline else "object" if position else None)
        if not bar or bar.owner != guid or bar.command != 4:
            info.update(status="unconfirmed")
            return True
        settled = not unit.spline or time.time() >= unit.spline.end_t()
        if settled and distance is not None and distance <= ARRIVAL_YARDS:
            info.update(status="arrived")
            return True
        return False

    if not play._wait(observe, max(0., end - time.monotonic())):
        info.update(status="timed_out")
    return info
