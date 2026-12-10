"""Server-scripted vehicle travel invoked through a quest's normal interaction."""

from dataclasses import dataclass
import math
import time

from wowcli.gameplay.vehicles import BOARDING_RANGE
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 170.0
BOARDING_TIMEOUT = 12.0
LANDING_RADIUS = 12.0


@dataclass(frozen=True)
class QuestRide:
    source_map: int
    boarding_entry: int
    vehicle_entry: int
    target_map: int
    landing: tuple[float, float, float]


RIDES = {
    27123: QuestRide(730, 45005, 45024, 646, (915.32, 503.90, -35.16)),  # Deepholm, Realm of Earth
}


def _on_ride(world, map_id, entry):
    play = world.play
    if world.map_id != map_id or not play.vehicle:
        return False
    vehicle = play.objs.get(play.vehicle_guid)
    return vehicle is not None and vehicle.entry == entry and play.vehicle_seat is not None


def _await(world, deadline, maps, condition, failure):
    play = world.play
    if not play._wait(lambda: play.is_dead() or world.map_id not in maps or condition(),
                      max(0.0, deadline - time.monotonic())):
        return failure
    if play.is_dead():
        return "character_unavailable"
    if world.map_id not in maps:
        return "unexpected_map"
    return None


def _progress(world, quest, status):
    emit_data(world, "quest_ride_progress", {
        "quest_id": quest, "status": status, "map_id": world.map_id,
        "vehicle_guid": str(world.play.vehicle_guid),
    })


def _take(world, quest, ride, deadline):
    play = world.play
    if world.map_id != ride.source_map:
        return "departure_map_required"
    if play.is_dead():
        return "character_unavailable"
    if play.vehicle or play.flight.airborne or world.on_transport:
        return "movement_unavailable"
    if play.quest_status(quest) != "complete":
        return "quest_not_ready"

    boarding = min((obj for obj in play.objects_of(ride.boarding_entry, ("unit",))
                    if obj.alive() and obj.position() is not None),
                   key=lambda obj: math.dist(world.pos, obj.position()), default=None)
    if boarding is None:
        return "boarding_npc_unavailable"

    def boarding_position():
        current = play.objs.get(boarding.guid)
        return current.position() if current is not None and current.alive() else None

    result = play.walk_to(boarding_position, BOARDING_RANGE, "quest-ride", [str(quest)],
                          timeout=max(0.0, deadline - time.monotonic()), fail="return",
                          require_path=True, abort_fn=play.is_dead)
    position = boarding_position()
    if result != "ok" or position is None or math.dist(world.pos, position) > BOARDING_RANGE + 1:
        return "boarding_npc_unreachable"
    if time.monotonic() >= deadline:
        return "timed_out"
    world.spellclick(boarding.guid)

    error = _await(world, min(deadline, time.monotonic() + BOARDING_TIMEOUT), {ride.source_map},
                   lambda: _on_ride(world, ride.source_map, ride.vehicle_entry), "boarding_unconfirmed")
    if error:
        return error
    _progress(world, quest, "boarded")

    error = _await(world, deadline, {ride.source_map, ride.target_map},
                   lambda: _on_ride(world, ride.target_map, ride.vehicle_entry) and play.pending_worldport is None,
                   "transfer_unconfirmed")
    if error:
        return error
    _progress(world, quest, "on_destination_vehicle")

    error = _await(world, deadline, {ride.target_map},
                   lambda: not play.vehicle and math.dist(world.pos, ride.landing) <= LANDING_RADIUS,
                   "landing_unconfirmed")
    return error or "arrived"


def execute(world, args):
    if not 1 <= len(args) <= 2 or not args[0].isdecimal() or (len(args) == 2 and not args[1].startswith("timeout=")):
        raise ValueError("usage: quest-ride QUEST_ID [timeout=SECONDS]")
    quest = int(args[0])
    ride = RIDES.get(quest)
    if ride is None:
        raise ValueError(f"no scripted ride for quest {quest}. Available quests: {', '.join(map(str, RIDES))}")
    timeout = float(args[1].partition("=")[2]) if len(args) == 2 else DEFAULT_TIMEOUT
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")

    status = _take(world, quest, ride, time.monotonic() + timeout)
    emit_data(world, "quest_ride_result", {
        "quest_id": quest, "status": status, "quest_status": world.play.quest_status(quest),
        "map_id": world.map_id, "position": world.pos, "target_map_id": ride.target_map,
    })
