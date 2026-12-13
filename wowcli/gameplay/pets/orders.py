"""Issue and observe combat pet orders independently of player movement."""

import math
import time

from wowcli.gameplay import targeting
from wowcli.gameplay.casting import ground_destination
from wowcli.gameplay.pets import actions


MOVE_TO = 0x07000004  # ACT_COMMAND | COMMAND_MOVE_TO
MAP_LIMIT = 64 * (1600 / 3) / 2 - .5  # GridDefines.h, IsValidMapCoord
ARRIVAL_YARDS = 1.5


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
