"""Pick up and use Isle of Conquest's inventory seaforium bombs."""

import math
import time

from wowcli.gameplay import item_use, pvp_conquest, pvp_objects, pvp_scoreboard
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 85
_PICKUP_RANGE = 3.0
_PLANT_RANGE = 6.0
_BLAST_WAIT = 18.0


def _take(world, source, team, remaining, blocked):
    match = world.pvp_match
    play = world.play

    def eligible(pile):
        return (source is None or pile["source"] == source) and (
            pile["source"] != "workshop" or match.objective_icons.get("workshop") == team + "_controlled")

    if source == "workshop" and match.objective_icons.get("workshop") != team + "_controlled":
        return {"status": "workshop_not_controlled"}

    def nearest():
        return next((pile for pile in pvp_conquest.visible_piles(world) if eligible(pile)), None)

    play._wait(lambda: blocked() or nearest() is not None, min(4, remaining()))
    if error := blocked():
        return {"status": error}
    target = nearest()
    if target is None:
        return {"status": "pile_unavailable"}

    guid = target["guid"]
    source = target["source"]
    item_id = pvp_conquest.BOMBS[source]
    details = {"pile_guid": guid, "source": source, "item_id": item_id}
    before = play.item_count(item_id)
    if before:
        return dict(details, status="already_carrying", remaining_in_bags=before)

    def stop():
        return blocked() or (None if eligible(target) else "workshop_not_controlled")

    if target["distance"] > _PICKUP_RANGE:
        reached = play.walk_to(lambda: target["position"], _PICKUP_RANGE, "pvp-seaforium", ["take", source],
                               timeout=remaining(), abort_fn=stop, fail="return", require_path=True)
        if error := stop():
            return dict(details, status=error)
        if reached != "ok":
            return dict(details, status="timed_out" if not remaining() else "pile_unreachable")

    live = next((row for row in pvp_conquest.visible_piles(world) if row["guid"] == guid), None)
    if live is None:
        return dict(details, status="pile_unavailable")
    if live["distance"] > _PICKUP_RANGE + 1:
        return dict(details, status="pile_unreachable")
    if not remaining():
        return dict(details, status="timed_out")

    world.gameobject_use(int(guid))
    play._wait(lambda: stop() or play.item_count(item_id) > before, min(6, remaining()))
    count = play.item_count(item_id)
    return dict(details, status=stop() or ("picked_up" if count > before else "pickup_unconfirmed"),
                remaining_in_bags=count)


def _plant(world, gate, source, team, remaining, blocked):
    play = world.play
    match = world.pvp_match
    gate_team = gate.split("_", 1)[0]
    if gate_team == team:
        return {"status": "friendly_gate"}
    state = match.objective_icons.get(gate)
    if state == "breached":
        return {"status": "already_destroyed", "gate_state": state}
    if state is None:
        return {"status": "gate_state_unconfirmed"}

    sources = (source,) if source is not None else pvp_conquest.BOMBS
    item_id = next((pvp_conquest.BOMBS[name] for name in sources
                    if play.item_count(pvp_conquest.BOMBS[name])), None)
    if item_id is None:
        return {"status": "not_carrying"}
    entry, yaw = pvp_conquest.GATES[gate]

    def visible_gate():
        return next(iter(pvp_objects.visible_objects(world, {entry})), None)

    def stop():
        if error := blocked():
            return error
        if match.objective_icons.get(gate) == "breached":
            return "already_destroyed"
        return None if play.item_count(item_id) else "not_carrying"

    target = visible_gate()
    if target is None:
        return {"status": "gate_unavailable"}
    if target["distance"] > _PLANT_RANGE:
        x, y, z = target["position"]
        nx, ny = math.cos(yaw), math.sin(yaw)
        side = 1 if (world.pos[0] - x) * nx + (world.pos[1] - y) * ny >= 0 else -1
        approach = (x + 4 * side * nx, y + 4 * side * ny, z)
        reached = play.walk_to(lambda: approach, 1.5, "pvp-seaforium", ["plant", gate],
                               timeout=remaining(), abort_fn=stop, fail="return", require_path=True)
        if error := stop():
            return {"status": error}
        if reached != "ok":
            return {"status": "timed_out" if not remaining() else "gate_unreachable"}

    target = visible_gate()
    if target is None or target["distance"] > _PLANT_RANGE:
        return {"status": "gate_unreachable"}
    if not remaining():
        return {"status": "timed_out"}
    item = next(((bag, slot, guid) for bag, slot, guid, entry, _ in play.inventory() if entry == item_id), None)
    if item is None:
        return {"status": "not_carrying"}

    before = pvp_objects.gate_health(world, target["guid"])
    play.face(target["position"])
    use = item_use.confirm(world, *item, item_id, timeout=min(6, remaining()), dest=target["position"])
    details = {"gate_guid": target["guid"], "item_use": use}
    if use["status"] not in ("executed", "consumed"):
        return dict(details, status="item_use_unconfirmed")

    def damaged():
        current = pvp_objects.gate_health(world, target["guid"])
        return before is not None and current is not None and current < before

    play._wait(lambda: blocked() or match.objective_icons.get(gate) == "breached" or damaged(),
               min(_BLAST_WAIT, remaining()))
    state = match.objective_icons.get(gate)
    after = pvp_objects.gate_health(world, target["guid"])
    details.update(pvp_objects.health_change(before, after))
    details["gate_state"] = state
    if state == "breached":
        return dict(details, status="breached", unlocked_keep=gate_team + "_keep")
    if error := blocked():
        return dict(details, status=error)
    return dict(details, status="damaged" if damaged() else "blast_unconfirmed")


def _run(world, action, gate, source, timeout):
    match = world.pvp_match
    deadline = time.monotonic() + timeout

    def blocked():
        if error := pvp_objects.unavailable(world, pvp_conquest.MAP_ID):
            return error
        if match.scoreboard and match.scoreboard["finished"]:
            return "match_finished"
        return None

    def remaining():
        return max(0.0, deadline - time.monotonic())

    if error := blocked():
        return {"status": error}
    player = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    if error := blocked():
        return {"status": error}
    if player is None:
        return {"status": "scoreboard_unconfirmed"}
    team = player["team"]
    result = _take(world, source, team, remaining, blocked) if action == "take" else _plant(
        world, gate, source, team, remaining, blocked)
    return dict(result, team=team)


def execute(world, args):
    usage = "usage: pvp-seaforium take [keep|workshop] or plant GATE [keep|workshop] [timeout=SECONDS]"
    if not args or args[0] not in ("take", "plant"):
        raise ValueError(usage)
    action, *options = args
    timeout = DEFAULT_TIMEOUT
    if options and options[-1].startswith("timeout="):
        timeout = int(options.pop().partition("=")[2])
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    gate = None
    if action == "plant":
        if not options:
            raise ValueError(usage)
        gate = options.pop(0).lower().replace("-", "_")
        if gate not in pvp_conquest.GATES:
            raise ValueError("choose " + ", ".join(pvp_conquest.GATES))
    if len(options) > 1 or (options and options[0] not in pvp_conquest.BOMBS):
        raise ValueError(usage)
    source = options[0] if options else None
    result = _run(world, action, gate, source, timeout)
    if gate is not None:
        result["gate"] = gate
    emit_data(world, "pvp_seaforium_result", dict(result, action=action, map_id=pvp_conquest.MAP_ID))
