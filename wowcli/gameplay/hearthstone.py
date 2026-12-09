"""Use a carried Hearthstone and verify arrival at the realm's bind point."""

import math
import time

from wowcli.gameplay import item_use
from wowcli.session import emit_data


ITEM_ID, SPELL_ID = 6948, 8690
DEFAULT_TIMEOUT = 25.0
BIND_RADIUS = 5.0


def _at_home(map_id, position, home):
    return (map_id == home["map_id"] and position is not None
            and math.dist(position, home["position"]) <= BIND_RADIUS)


def _return_home(world, timeout):
    player = world.play
    home = world.npc_services.home_location(world)
    result = {"home": home, "from": {"map_id": world.map_id, "position": world.pos}}
    if home["status"] != "known":
        return dict(result, status="unknown_home")
    if _at_home(world.map_id, world.pos, home):
        return dict(result, status="already_home")
    item = player.find_item(ITEM_ID)
    if item is None:
        return dict(result, status="missing_hearthstone")

    bag, slot, guid = item
    previous = player.teleport_arrival
    deadline = time.monotonic() + timeout
    used = item_use.confirm(world, bag, slot, guid, ITEM_ID, timeout=timeout)
    result["item_use"] = used
    if used["status"] != "executed":
        return dict(result, status=used["status"])
    if used["spell_id"] != SPELL_ID:
        return dict(result, status="unexpected_spell")

    def arrived():
        landing = player.teleport_arrival
        return landing if (landing is not None and landing is not previous
                           and _at_home(landing["map_id"], landing["position"], home)) else None

    player._wait(arrived, max(0, deadline - time.monotonic()))
    landing = arrived()
    if landing is None:
        return dict(result, status="arrival_unconfirmed")
    return dict(result, status="arrived", arrival=landing)


def execute(world, args, options):
    if args or options.keys() - {"timeout"}:
        raise ValueError("usage: hearthstone [timeout=SECONDS]")
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("hearthstone timeout must be finite and positive")
    if world.play.me() is None:
        raise ValueError("player state has not arrived yet")
    emit_data(world, "hearthstone_result", _return_home(world, timeout))
