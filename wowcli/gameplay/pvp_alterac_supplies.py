"""Collect and deliver Alterac Valley's faction-specific mine supplies."""

import math
import time

from wowcli.gameplay import pvp_alterac, pvp_objects, pvp_scoreboard, quest_rewards
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 420
_REQUIRED = 10
_RANGE = 3.0
_OPEN_KNEELING = 6478
# The team's own quartermaster offers both repeatable supply quests.
_QUARTERMASTERS = {
    "alliance": (12096, (587.633, -45.9816, 37.5438)),
    "horde": (12097, (-1293.79, -194.407, 72.4398)),
}
_SUPPLIES = {
    "irondeep_mine": (178785, 17522, {"alliance": 5892, "horde": 6985}),
    "coldtooth_mine": (178784, 17542, {"alliance": 6982, "horde": 5893}),
}


def _quartermaster(world, team, action, remaining, blocked):
    play = world.play
    entry, anchor = _QUARTERMASTERS[team]

    def giver():
        return play.nearest(entry, ("unit",), lambda obj: obj.alive() and obj.position() is not None)

    def destination():
        target = giver()
        return target.position() if target else anchor

    walked = play.walk_to(destination, _RANGE, "pvp-supplies", [action], timeout=remaining(),
                          abort_fn=blocked, fail="return", require_path=True)
    if error := blocked():
        return None, error
    if walked != "ok":
        return None, "quartermaster_unreachable"
    play._wait(lambda: blocked() or giver() is not None, min(3, remaining()))
    target = giver()
    if error := blocked():
        return None, error
    if target is None:
        return None, "quartermaster_unavailable"
    if math.dist(world.pos, target.position()) > _RANGE + 1:
        return None, "quartermaster_unreachable"
    return target, None


def _open_supply(world, guid, remaining, blocked, item):
    play = world.play
    world.loot_state.clear_windows()

    def opened():
        return any(row["source_guid"] == guid for row in world.loot_state.windows.values())

    world.gameobject_use(guid)
    play._wait(lambda: opened() or blocked(), min(0.75, remaining()))
    if not opened() and not blocked():
        world.casts.run(world, _OPEN_KNEELING, guid, min(6.0, remaining()))
        play._wait(lambda: opened() or blocked(), min(1.5, remaining()))
    if not opened() or blocked():
        return False
    before = play.item_count(item)
    world.loot_all(min(3.0, remaining()))
    play._wait(lambda: blocked() or play.item_count(item) > before, min(1.5, remaining()))
    return play.item_count(item) > before


def _collect(world, point, team, quest, box, item, remaining, blocked):
    play = world.play
    anchor, _ = pvp_alterac.MINES[point]
    used = set()
    picked_from = []
    initial = play.item_count(item)

    def unavailable():
        if error := blocked():
            return error
        if world.pvp_match.objective_icons.get(point) != team + "_controlled":
            return "mine_not_controlled"
        if quest not in play.quest_log() or play.quest_status(quest) == "failed":
            return "quest_not_active"
        return None

    def boxes():
        return [row for row in pvp_objects.visible_objects(world, {box}) if row["guid"] not in used]

    def report(status):
        count = play.item_count(item)
        return {"status": status, "count": count, "collected": max(0, count - initial),
                "box_guids": picked_from}

    if error := unavailable():
        return report(error)
    if initial >= _REQUIRED:
        return report("ready_to_turn_in")
    if not boxes():
        reached = play.walk_to(lambda: anchor, 12, "pvp-supplies", ["collect", point],
                               timeout=remaining(), abort_fn=lambda: unavailable() or boxes(),
                               fail="return", require_path=True)
        if error := unavailable():
            return report(error)
        if reached != "ok" and not boxes():
            return report("mine_unreachable")

    while play.item_count(item) < _REQUIRED:
        if error := unavailable():
            return report(error)
        target = next(iter(boxes()), None)
        if target is None:
            return report("partially_collected" if picked_from else "supplies_unavailable")
        guid = target["guid"]
        used.add(guid)
        if target["distance"] > _RANGE:
            reached = play.walk_to(lambda: target["position"], _RANGE, "pvp-supplies", ["collect", point],
                                   timeout=remaining(), abort_fn=unavailable, fail="return", require_path=True)
            if error := unavailable():
                return report(error)
            if reached != "ok":
                continue
        current = play.objs.get(int(guid))
        if current is None or current.position() is None or math.dist(world.pos, current.position()) > _RANGE + 1:
            continue
        if _open_supply(world, int(guid), remaining, unavailable, item):
            picked_from.append(guid)

    return report("ready_to_turn_in")


def _run(world, point, action, budget, money_field):
    if world.map_id != pvp_alterac.MAP_ID:
        return {"status": "outside_alterac"}
    box, item, quests = _SUPPLIES[point]
    play = world.play
    deadline = time.monotonic() + budget

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def blocked():
        if (error := pvp_objects.unavailable(world, pvp_alterac.MAP_ID)) or play.pending_worldport is not None:
            return error or "character_unavailable"
        if world.pvp_match.scoreboard and world.pvp_match.scoreboard["finished"]:
            return "match_finished"
        if not remaining():
            return "timed_out"
        return None

    if error := blocked():
        return {"status": error}
    player = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    if player is None:
        return {"status": blocked() or "scoreboard_unconfirmed"}
    team = player["team"]
    quest = quests[team]
    details = {"team": team, "quest_id": quest, "item_entry": item, "required": _REQUIRED}
    if action == "collect":
        return dict(details, **_collect(world, point, team, quest, box, item, remaining, blocked))

    active = quest in play.quest_log() and play.quest_status(quest) != "failed"
    if action == "accept" and active:
        return dict(details, status="already_active")
    if action == "turn-in":
        if not active:
            return dict(details, status="quest_not_active")
        count = play.item_count(item)
        if count < _REQUIRED:
            return dict(details, status="requirements_missing", count=count)

    giver, error = _quartermaster(world, team, action, remaining, blocked)
    if error:
        return dict(details, status=error)
    details["quartermaster_guid"] = str(giver.guid)
    if action == "accept":
        play.face(giver.position())
        play.questgiver_hello(giver.guid)
        world.pump(0.3)
        if error := blocked():
            return dict(details, status=error)
        world.quest_accept(quest, giver.guid)
        play._wait(lambda: blocked() or quest in play.quest_log(), min(5, remaining()))
        return dict(details, status="accepted" if quest in play.quest_log() else blocked() or "accept_unconfirmed")

    play._wait(lambda: blocked() or play.quest_status(quest) == "complete", min(3, remaining()))
    if error := blocked():
        return dict(details, status=error)
    if play.quest_status(quest) != "complete":
        return dict(details, status="quest_completion_unconfirmed")
    before = play.item_count(item)
    offer = quest_rewards.open_offer(world, giver, quest)
    if error := blocked():
        return dict(details, status=error)
    if offer["status"] != "offered":
        return dict(details, status=offer["status"])
    receipt = quest_rewards.claim(world, quest, None, money_field)
    return dict(details, status=receipt["status"], count=play.item_count(item),
                delivered=max(0, before - play.item_count(item)), receipt=receipt["receipt"])


def execute(world, args, money_field):
    usage = "usage: pvp-supplies MINE accept|collect|turn-in [timeout=SECONDS]"
    if (len(args) not in (2, 3) or args[1] not in ("accept", "collect", "turn-in")
            or (len(args) == 3 and not args[2].startswith("timeout="))):
        raise ValueError(usage)
    point = args[0].lower().replace("-", "_")
    if point not in _SUPPLIES:
        raise ValueError("available supply mines: " + ", ".join(_SUPPLIES))
    timeout = int(args[2].partition("=")[2]) if len(args) == 3 else DEFAULT_TIMEOUT
    if timeout <= 0:
        raise ValueError("timeout must be a positive number")
    action = args[1]
    result = _run(world, point, action, timeout, money_field)
    emit_data(world, "pvp_supplies_result", dict(result, point=point, action=action))
