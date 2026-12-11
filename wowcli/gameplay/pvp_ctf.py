"""Named flag actions for capture-the-flag battlegrounds."""

import math
import struct
import time

from wowcli.gameplay import pvp_eye, pvp_flags, pvp_scoreboard
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 180
_INTERACT_RANGE = 4.0
_TRIGGER_RANGE = 1.5
_OPPOSITE_TEAM = {"alliance": "horde", "horde": "alliance"}


def _flag_state(world, owner):
    match = world.pvp_match
    if owner != "neutral":
        value = match.flag_positions.get(pvp_flags.TEAM_FLAG_FIELDS[owner])
        return {1: "carried", -1: "dropped", 0: "at_base"}.get(value)
    flag = match.netherstorm_flag
    if flag in ("alliance_carried", "horde_carried"):
        return "carried"
    return "at_base" if flag == "at_center" else flag


def _carrying(world):
    auras = world.play.combat.auras.get(world.char_guid, {})
    spells = {aura["spell_id"] for _, aura in auras.values()}
    return next((owner for owner in pvp_flags.FLAG_BASES[world.map_id]
                 if pvp_flags.FLAG_AURAS[owner] in spells), None)


def _target(world, owner, require_drop=False):
    state = _flag_state(world, owner)
    if state == "carried":
        return None
    if require_drop or state == "dropped":
        allowed = ("dropped",)
    else:
        allowed = ("at_base", "dropped")
    return next((row for row in pvp_flags.visible_flags(world)
                 if row["flag_owner"] == owner and row["status"] in allowed), None)


def _score_result(world, baseline, field, success, remaining):
    score = pvp_scoreboard.refresh_player(world, min(5, remaining()), allow_finished=True)
    before = baseline["objectives"].get(field)
    after = score["objectives"].get(field) if score else None
    if before is not None and after is not None and after > before:
        return {"status": success, field: after}
    return {"status": "score_unconfirmed"}


def _interact(world, action, baseline, remaining, unavailable):
    team = baseline["team"]
    returning = action == "return"
    owner = team if returning else ("neutral" if world.map_id == pvp_eye.MAP_ID else _OPPOSITE_TEAM[team])
    details = {"team": team, "flag_owner": owner}
    play = world.play

    def stopped():
        if error := unavailable():
            return error
        if not returning and _carrying(world) is not None:
            return "already_carrying"
        if _flag_state(world, owner) == "carried":
            return "flag_carried"
        return None

    if error := stopped():
        return dict(details, status=error)
    target = _target(world, owner, returning)
    if target is None and (returning or _flag_state(world, owner) == "dropped"):
        play._wait(lambda: stopped() or _target(world, owner, returning) is not None, min(4, remaining()))
        target = _target(world, owner, returning)
        if target is None:
            state = _flag_state(world, owner)
            status = "flag_not_dropped" if returning and state == "at_base" else "flag_unavailable"
            return dict(details, status=stopped() or status)

    position = target["position"] if target else pvp_flags.FLAG_BASES[world.map_id][owner]
    reached = play.walk_to(lambda: position, _INTERACT_RANGE, "pvp-ctf", [action],
                           timeout=remaining(), abort_fn=stopped, fail="return", require_path=True)
    if error := stopped():
        return dict(details, status=error)
    if reached != "ok":
        return dict(details, status="timed_out" if not remaining() else "flag_unreachable")

    def in_range():
        row = _target(world, owner, returning)
        return row if row is not None and row["distance"] <= _INTERACT_RANGE + 1 else None

    play._wait(lambda: stopped() or in_range() is not None, min(4, remaining()))
    if error := stopped():
        return dict(details, status=error)
    target = in_range()
    if not remaining():
        return dict(details, status="timed_out")
    if target is None:
        return dict(details, status="flag_unavailable")

    details["flag_guid"] = target["guid"]
    details["previous_state"] = target["status"]
    world.gameobject_use(int(target["guid"]))
    if returning:
        play._wait(lambda: unavailable() or int(target["guid"]) not in play.objs
                   or _flag_state(world, owner) != "dropped", min(6, remaining()))
        if error := unavailable():
            return dict(details, status=error)
        return {**details, **_score_result(world, baseline, "flag_returns", "returned", remaining)}

    play._wait(lambda: unavailable() or _carrying(world) == owner, min(8, remaining()))
    if error := unavailable():
        return dict(details, status=error)
    return dict(details, status="picked_up" if _carrying(world) == owner else "pickup_unconfirmed")


def _delivery_points(world):
    try:
        known = pvp_flags.DELIVERY_TRIGGERS[world.map_id]
        by_id = {trigger.id: trigger for trigger in world.client_catalog.area_triggers()
                 if trigger.map_id == world.map_id and trigger.id in known.values()}
    except (OSError, ValueError, struct.error):
        return {}
    return {point: by_id[trigger_id] for point, trigger_id in known.items() if trigger_id in by_id}


def _delivery_site(world, team, point, points):
    if world.map_id != pvp_eye.MAP_ID:
        if point is not None:
            raise ValueError("deliver takes a point name only in Eye of the Storm")
        return team
    if point is not None:
        if point not in pvp_flags.DELIVERY_TRIGGERS[pvp_eye.MAP_ID]:
            raise ValueError("choose blood_elf_tower, fel_reaver_ruins, mage_tower or draenei_ruins")
        return point
    controlled = [name for name in points if world.pvp_match.objective_icons.get(name) == team + "_controlled"]
    return min(controlled, key=lambda name: math.dist(world.pos, points[name].center), default=None)


def _deliver(world, baseline, point, remaining, unavailable):
    play = world.play
    team = baseline["team"]
    owner = _carrying(world)
    if owner is None:
        return {"team": team, "status": "not_carrying"}
    points = _delivery_points(world)
    if not points:
        return {"team": team, "flag_owner": owner, "status": "delivery_trigger_unavailable"}
    site = _delivery_site(world, team, point, points)
    details = {"team": team, "flag_owner": owner, "destination": site}
    if site is None:
        return dict(details, status="no_controlled_tower")
    trigger = points.get(site)
    if trigger is None:
        return dict(details, status="delivery_trigger_unavailable")

    eye = world.map_id == pvp_eye.MAP_ID

    def blocked():
        if error := unavailable():
            return error
        if eye and world.pvp_match.objective_icons.get(site) != team + "_controlled":
            return "tower_not_controlled"
        if not eye and _flag_state(world, team) in ("carried", "dropped"):
            return "own_flag_away"
        return None

    if error := blocked():
        return dict(details, status=error)
    inside_at_launch = trigger.contains(world.pos)
    reached = play.walk_to(lambda: trigger.center, _TRIGGER_RANGE, "pvp-ctf", ["deliver", site],
                           timeout=remaining(), abort_fn=lambda: blocked() or _carrying(world) != owner,
                           fail="return", require_path=True)
    if error := blocked():
        return dict(details, status=error)
    if _carrying(world) == owner:
        if reached != "ok":
            return dict(details, status="timed_out" if not remaining() else "delivery_unreachable")
        if inside_at_launch and trigger.contains(world.pos):
            # The character may already be standing in the trigger when their flag is returned.
            world.areatrigger(trigger.id, entered=1)
        play._wait(lambda: blocked() or _carrying(world) != owner, min(6, remaining()))

    if error := blocked():
        return dict(details, status=error)
    if _carrying(world) == owner:
        return dict(details, status="delivery_unconfirmed")
    result = _score_result(world, baseline, "flag_captures", "captured", remaining)
    if result["status"] != "captured" and not trigger.contains(world.pos):
        return dict(details, status="flag_lost")
    return {**details, **result}


def execute(world, args):
    usage = "usage: pvp-ctf take|return|deliver [POINT] [timeout=SECONDS]"
    if not args or args[0] not in ("take", "return", "deliver"):
        raise ValueError(usage)
    action, *options = args
    timeout = DEFAULT_TIMEOUT
    if options and options[-1].startswith("timeout="):
        timeout = int(options.pop().partition("=")[2])
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    if len(options) > (1 if action == "deliver" else 0):
        raise ValueError(usage)
    point = options[0].lower().replace("-", "_") if options else None
    map_id = world.map_id
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def unavailable():
        play = world.play
        if (world.map_id != map_id or world.pos is None or play.is_dead()
                or play.vehicle or play.flight.airborne or world.on_transport):
            return "character_unavailable"
        return None

    if map_id not in pvp_flags.FLAG_BASES:
        result = {"status": "outside_flag_battleground"}
    elif action == "return" and map_id == pvp_eye.MAP_ID:
        result = {"status": "return_unavailable"}
    elif error := unavailable():
        result = {"status": error}
    else:
        baseline = pvp_scoreboard.refresh_player(world, min(5, remaining()))
        if baseline is None:
            status = "match_finished" if world.pvp_match.scoreboard and world.pvp_match.scoreboard["finished"] else "scoreboard_unconfirmed"
            result = {"status": status}
        elif action == "deliver":
            result = _deliver(world, baseline, point, remaining, unavailable)
        else:
            result = _interact(world, action, baseline, remaining, unavailable)
    emit_data(world, "pvp_ctf_result", dict(result, map_id=map_id, action=action))
