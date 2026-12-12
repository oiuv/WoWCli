"""Spell-click taxi flights on a single map."""

import math

from wowcli.gameplay.services import TAXI_OK, TAXI_REPLY


def requirement(world, portal):
    if portal.required_class is not None and world.char_class != portal.required_class:
        return "class_required"
    quest = portal.required_quest
    if quest is not None and world.play.quest_status(quest) not in {"complete", "rewarded"}:
        # A missing completion bitmap or QuestV2.dbc leaves past rewards unknown.
        if world.quest_progress.completed(quest) is False:
            return "quest_required"
    return None


def take_flight(world, portal, guid, remaining):
    play, replies = world.play, world.npc_services.replies

    def interruption():
        if play.is_dead():
            return "character_unavailable"
        if (world.map_id != portal.source_map or play.pending_worldport is not None
                or play.teleport_arrival is not previous):
            return "unexpected_arrival"
        if replies.get(TAXI_REPLY, TAXI_OK) != TAXI_OK:
            return "flight_rejected"
        return None

    if play.on_taxi():
        return {"status": "character_unavailable"}
    previous = play.teleport_arrival
    replies.pop(TAXI_REPLY, None)
    world.spellclick(guid)
    play._wait(lambda: play.taxi_spline is not None or interruption(), min(8.0, remaining()))
    if failure := interruption():
        return {"status": failure, "result": replies.get(TAXI_REPLY)}
    if play.taxi_spline is None:
        return {"status": "flight_unconfirmed" if remaining() else "timed_out"}

    _, map_id, spline_id, end = play.taxi_spline
    # The world session acknowledges the movement spline. Wait for the
    # server to release the character before allowing the next walking leg.
    play._wait(lambda: not play.on_taxi() or interruption(), remaining())
    if failure := interruption():
        return {"status": failure}
    if play.on_taxi():
        return {"status": "timed_out"}
    arrival = {"kind": "taxi", "map_id": world.map_id, "position": world.pos, "spline_id": spline_id}
    matched = (map_id == portal.target_map and math.dist(end, portal.destination) <= 3.0
               and math.dist(world.pos, portal.destination) <= 3.0)
    return {"status": "arrived" if matched else "unexpected_arrival", "arrival": arrival}
