"""Observe and operate the native Strand of the Ancients siege vehicles."""

import math
import time

from wowcli.gameplay import pvp_objects, pvp_scoreboard, pvp_strand, vehicles
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 45
_DEMOLISHER = 28781
_CANNON = 27894
_TYPES = {_DEMOLISHER: "demolisher", _CANNON: "cannon"}
_BOULDER, _ROCKET = 52338, 49872
_SPELLCLICK = 0x01000000
_NOT_SELECTABLE = 0x02000000
_BOARD_RANGE = 4.0


def _clickable(unit):
    return unit.alive() and bool(unit.npc_flags & _SPELLCLICK) and not unit.unit_flags & _NOT_SELECTABLE


def visible(world, objectives):
    if world.pos is None:
        return []
    attacking = objectives.get("attacking_team")
    rows = []
    for unit in world.play.objs.values():
        if unit.kind != "unit" or unit.entry not in _TYPES or (point := unit.position()) is None:
            continue
        team = attacking if unit.entry == _DEMOLISHER else pvp_strand.OTHER_TEAM.get(attacking)
        rows.append({"guid": str(unit.guid), "entry": unit.entry, "type": _TYPES[unit.entry], "team": team,
                     "position": point, "distance": round(math.dist(world.pos, point), 2),
                     "health": unit.health, "max_health": unit.max_health, "clickable": _clickable(unit)})
    return sorted(rows, key=lambda row: (row["distance"], row["guid"]))


def _board(world, entry, guid, remaining, blocked):
    play = world.play
    vehicle = vehicles.snapshot(world)
    if vehicle["status"] == "driver" and vehicle["entry"] == entry and (guid is None or vehicle["vehicle_guid"] == guid):
        return {"status": "already_seated", "vehicle": vehicle}
    if pvp_objects.unavailable(world, pvp_strand.MAP_ID) or play.controlled_guid():
        return {"status": "character_unavailable"}
    row = next((row for row in visible(world, {}) if row["entry"] == entry and row["clickable"]
                and (guid is None or row["guid"] == guid)), None)
    if row is None:
        return {"status": "vehicle_unavailable"}
    vehicle_guid = int(row["guid"])

    def destination():
        unit = play.objs.get(vehicle_guid)
        return unit.position() if unit is not None and _clickable(unit) else None

    if row["distance"] > _BOARD_RANGE:
        reached = play.walk_to(destination, _BOARD_RANGE, "pvp-siege", ["board", str(vehicle_guid)],
                               timeout=remaining(), abort_fn=blocked, fail="return", require_path=True)
        if error := blocked():
            return {"status": error}
        if reached != "ok":
            return {"status": "vehicle_unreachable" if remaining() else "timed_out"}
    point = destination()
    if point is None or math.dist(world.pos, point) > _BOARD_RANGE + 0.5:
        return {"status": "vehicle_unavailable"}
    if not remaining():
        return {"status": "timed_out"}

    def seated():
        bar = play.control_bar
        return (play.vehicle_guid == vehicle_guid and play.vehicle_control_guid == vehicle_guid
                and play.vehicle_seat is not None and bar is not None and bar.owner == vehicle_guid)

    world.spellclick(vehicle_guid)
    play._wait(lambda: seated() or blocked(), min(8, remaining()))
    return {"status": blocked() or ("seated" if seated() else "boarding_unconfirmed"),
            "vehicle_guid": row["guid"], "vehicle": vehicles.snapshot(world)}


def _fire(world, entry, token, personal, remaining, blocked):
    play = world.play
    vehicle = vehicles.snapshot(world)
    if vehicle["status"] != "driver" or vehicle["entry"] != entry or not vehicle["action_bar_received"]:
        return {"status": "not_driving", "required_vehicle": _TYPES[entry]}
    kind = "go" if entry == _DEMOLISHER else "unit"
    gate = token if kind == "go" else None
    if gate:
        if gate not in pvp_strand.GATE_ENTRIES:
            return {"status": "use_gate_name"}
        previous_state = world.pvp_match.objective_icons.get(gate)
        if previous_state == "destroyed":
            return {"status": "already_destroyed", "gate": gate}
        target = next(iter(play.objects_of(pvp_strand.GATE_ENTRIES[gate], ("go",))), None)
        spell, counter = _BOULDER, "gates_destroyed"
    else:
        target = play.objs.get(int(token)) if token.isascii() and token.isdecimal() else None
        if target is not None and (target.kind != "unit" or target.entry != _DEMOLISHER or not target.alive()):
            target = None
        spell, counter = _ROCKET, "demolishers_destroyed"
    point = target.position() if target is not None else None
    if point is None:
        return {"status": "target_unavailable"}
    action = next((action for action in vehicle["actions"] if action["spell_id"] == spell), None)
    if action is None:
        return {"status": "weapon_unavailable"}

    def health():
        if gate:
            return pvp_objects.gate_health(world, target.guid)
        unit = play.objs.get(target.guid)
        return unit.health if unit is not None else None

    before = health()

    def damaged():
        current = health()
        return before is not None and current is not None and current < before

    def destroyed():
        return (world.pvp_match.objective_icons.get(gate) == "destroyed" if gate else health() == 0)

    play.face(point)
    cast = vehicles.cast(world, spell, action["slot"], int(vehicle["vehicle_guid"]), None,
                         destination=point, elevation=None, speed=None, timeout=min(5, remaining()))
    details = {"target_guid": str(target.guid), "gate": gate, "cast": cast}
    if cast["status"] != "executed":
        return dict(details, status=cast["status"])

    play._wait(lambda: blocked() or damaged() or destroyed(), min(7, remaining()))
    if gate:
        details.update(gate_state=world.pvp_match.objective_icons.get(gate))
        details.update(pvp_objects.health_change(before, health()))
    else:
        details.update(previous_health=before, health=health())
    if error := blocked():
        return dict(details, status=error)
    if destroyed() or (not gate and health() is None):
        after = pvp_scoreboard.refresh_player(world, min(5, remaining()))
        prior = personal["objectives"].get(counter)
        count = after["objectives"].get(counter) if after else None
        if prior is not None and count is not None and count > prior:
            return dict(details, status="destroyed", **{counter: count})
        return dict(details, status="destruction_unconfirmed")
    return dict(details, status="damaged" if damaged() else "impact_unconfirmed")


def _run(world, action, target, timeout):
    if world.map_id != pvp_strand.MAP_ID:
        return {"status": "outside_strand"}
    play = world.play
    match = world.pvp_match
    attacker = match.objective_icons.get("attacking_team")
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def blocked():
        if world.map_id != pvp_strand.MAP_ID or world.pos is None or play.is_dead():
            return "character_unavailable"
        if match.scoreboard and match.scoreboard["finished"]:
            return "match_finished"
        if match.objective_icons.get("attacking_team") != attacker:
            return "round_changed"
        if attacker is None or match.world_states.get(pvp_strand.TIMER_VISIBLE_FIELD) != 1:
            return "round_inactive"
        return None

    if error := blocked():
        return {"status": error}
    personal = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    if error := blocked():
        return {"status": error}
    if personal is None:
        return {"status": "scoreboard_unconfirmed"}
    team = personal["team"]
    entry = _DEMOLISHER if team == attacker else _CANNON
    result = (_board(world, entry, target, remaining, blocked) if action == "board"
              else _fire(world, entry, target, personal, remaining, blocked))
    return dict(result, team=team, vehicle_type=_TYPES[entry])


def execute(world, args):
    usage = "usage: pvp-siege board [GUID] | fire GATE_OR_DEMOLISHER_GUID [timeout=SECONDS]"
    if not args or args[0] not in ("board", "fire"):
        raise ValueError(usage)
    action, *options = args
    timeout = float(options.pop().partition("=")[2]) if options and options[-1].startswith("timeout=") else DEFAULT_TIMEOUT
    if (not math.isfinite(timeout) or timeout <= 0 or len(options) > 1
            or (action == "fire" and not options) or (action == "board" and options and not options[0].isdecimal())):
        raise ValueError(usage)
    target = options[0].lower().replace("-", "_") if options else None
    result = _run(world, action, target, timeout)
    emit_data(world, "pvp_siege_result", dict(result, action=action, map_id=world.map_id))
