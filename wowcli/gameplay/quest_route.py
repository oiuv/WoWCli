"""Preview an ordered ground route between active quest markers."""

import math

from navpath.nav import NavError, NavTimeout
from wowcli.gameplay.quest_navigation import find_destination, marker_regions
from wowcli.gameplay.quest_progress import quest_objectives
from wowcli.session import ActionDeadlineExceeded


USAGE = "usage: quest-route [QUEST_ID ...] [limit=N] [timeout=SECONDS]"


def _options(args):
    ids, options = [], {}
    for arg in args:
        key, equal, value = arg.partition("=")
        if equal and key in {"limit", "timeout"} and key not in options:
            options[key] = value
        elif not equal and key.isdecimal() and 0 < int(key) <= 0xFFFFFFFF:
            ids.append(int(key))
        else:
            raise ValueError(USAGE)
    limit = int(options.get("limit", 5))
    timeout = float(options.get("timeout", 20))
    if not 1 <= limit <= 25 or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(USAGE)
    return dict.fromkeys(ids), limit, timeout


def _candidates(world, discovery, requested, replies, map_id):
    active = world.play.quest_log()
    candidates, skipped = {}, []
    for quest in requested:
        status = world.play.quest_status(quest)
        definition = discovery.quests.get(quest)
        markers = replies.get(quest)
        if quest not in active or status not in {"complete", "incomplete"}:
            reason = "not_active" if quest not in active else status
        elif markers is None:
            reason = "marker_reply_unconfirmed"
        elif not markers:
            reason = "no_markers"
        elif status == "incomplete" and not (definition and definition["found"]):
            reason = "quest_details_unconfirmed"
        else:
            if status == "complete":
                eligible = {-1}
            else:
                remaining = {row["id"] for row in quest_objectives(world, definition, active[quest], status)
                             if row["complete"] is not True}
                eligible = {marker["objective_index"] for marker in markers
                            if marker["objective_index"] >= 0 and marker["objective"] in remaining}
            local = {index: list(marker_regions(markers, map_id, index)) for index in sorted(eligible)}
            for index, regions in local.items():
                if regions:
                    candidates[quest, index] = regions
            if any(local.values()):
                continue
            reason = "no_eligible_marker_on_map"
        skipped.append({"quest": quest, "reason": reason})
    return candidates, skipped


def preview(world, discovery, writer, navigation, args):
    ids, limit, timeout = _options(args)
    map_id, start = world.map_id, world.pos
    result = {"map_id": map_id, "position": start, "stops": [], "skipped": [], "total_yards": 0.0}
    if navigation is None:
        return dict(result, status="navigation_unavailable")
    if map_id is None or start is None or world.play.me() is None:
        return dict(result, status="position_unavailable")
    requested = tuple(ids or world.play.quest_log())
    options = {}
    previous = start
    try:
        with world.action_budget(timeout):
            discovery.prime_quests(world, requested)
            replies = discovery.lookup_marker_batch(world, writer, requested)
            if world.map_id != map_id or world.pos != start:
                return dict(result, status="position_changed")
            options, result["skipped"] = _candidates(world, discovery, requested, replies, map_id)
            while options and len(result["stops"]) < limit:
                reachable = []
                for (quest, index), regions in options.items():
                    world.check_action_budget()
                    selection = find_destination(world, navigation, regions, index, None, previous)
                    if selection is not None:
                        reachable.append((selection["path_length"], quest, index, selection))
                if not reachable:
                    result["skipped"].extend({"quest": quest, "objective_index": index, "reason": "no_ground_route"}
                                             for quest, index in options)
                    options.clear()
                    break
                length, quest, index, selection = min(reachable)
                options.pop((quest, index))
                result["stops"].append(dict(selection, quest=quest, objective_index=index,
                                            title=discovery.quests.get(quest, {}).get("title"),
                                            kind="turn-in" if index == -1 else "objective", from_position=previous))
                result["total_yards"] += length
                previous = selection["path_end"]
    except (ActionDeadlineExceeded, NavTimeout):
        return dict(result, status="navigation_timeout", remaining=len(options))
    except NavError:
        return dict(result, status="navigation_unavailable", remaining=len(options))
    return dict(result, status="ok" if result["stops"] else "no_reachable_stops", remaining=len(options))
