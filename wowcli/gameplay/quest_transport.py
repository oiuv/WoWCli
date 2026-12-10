"""Server-driven quest arrivals for scheduled transports."""

from dataclasses import dataclass
import math
import time

from wowcli.session import emit_data


RESCUE_ALLOWANCE = 25
VASHJIR_MAP = 0
VASHJIR_SPLASH = (-4620.0, 3850.0, -15.0)


@dataclass(frozen=True)
class QuestVoyage:
    quest: int
    entry: int
    departure_node: int
    sea_node: int
    rescue: tuple[float, float, float]


VOYAGES = {
    14482: QuestVoyage(14482, 197195, 4, 11, (-4458.93, 3801.23, -81.92)),
    25924: QuestVoyage(25924, 203466, 12, 4, (-4609.82, 3981.23, -70.54)),
}


def wait_for_rescue(world, voyage, deadline):
    play = world.play
    previous = play.teleport_arrival
    rescue_started = False
    arrived = False
    while time.monotonic() < deadline:
        if play.is_dead():
            return "character_unavailable"
        state = play.quest_status(voyage.quest)
        if state not in {"incomplete", "complete", "rewarded"}:
            return "quest_not_in_progress"
        arrival = play.teleport_arrival
        if (arrival is not None and arrival is not previous and not world.on_transport
                and play.pending_worldport is None and arrival["map_id"] == world.map_id == VASHJIR_MAP):
            if not rescue_started and math.dist(arrival["position"], VASHJIR_SPLASH) <= 4.0:
                emit_data(world, "transport_ride_progress", {
                    "entry": voyage.entry, "quest_id": voyage.quest, "status": "rescue_started",
                    "map_id": world.map_id,
                })
                rescue_started = True
            arrived = math.dist(arrival["position"], voyage.rescue) <= 4.0
            if arrived and state in {"complete", "rewarded"}:
                return "arrived"
        world.pump(0.5)
    return "quest_completion_unconfirmed" if arrived else "rescue_unconfirmed"
