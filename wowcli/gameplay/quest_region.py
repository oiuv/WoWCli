"""Use the character's observed quests and map data to review one zone."""

from wowcli.gameplay import exploration, location, quest_turnins
from wowcli.gameplay.quest_map import describe_marker
from wowcli.gameplay.quest_progress import quest_objectives
from wowcli.session import emit_data


COMMAND = "quest-region"
USAGE = "usage: quest-region [ZONE_ID] [map=MAP_ID]"
SECTIONS = {"complete": "ready_to_turn_in", "incomplete": "in_progress", "failed": "failed"}


def _chart(world, args):
    zone = map_id = None
    for arg in args:
        if arg.isdecimal() and zone is None and 0 < int(arg) <= 0xFFFFFFFF:
            zone = int(arg)
        elif arg.startswith("map=") and arg[4:].isdecimal() and map_id is None and int(arg[4:]) <= 0xFFFFFFFF:
            map_id = int(arg[4:])
        else:
            raise ValueError(USAGE)
    if zone is None:
        if map_id is not None:
            raise ValueError(USAGE)
        zone = location.current(world)["zone_id"]
        if zone is None:
            raise ValueError("wait for the current zone or specify a zone ID")
        map_id = world.map_id
    return location.select_chart(world, zone, map_id)


def _eligible(world, quest, entry, definition, markers, chart):
    state = world.play.quest_status(quest)
    if state not in SECTIONS:
        return None
    complete = state == "complete"
    tasks = quest_objectives(world, definition, entry, state)
    pending = [task for task in tasks if task["complete"] is not True]
    objectives = {task["id"] for task in pending}
    relevant = []
    in_map = world.map_id == chart["map_id"]
    for marker in markers:
        if marker["map"] != chart["map_id"] or marker["area"] not in chart["chart_ids"]:
            continue
        index = marker["objective_index"]
        if (complete and index == -1 or state == "incomplete" and index >= 0
                and (not tasks or marker["objective"] in objectives)):
            row = describe_marker(marker, world.map_id, world.pos)
            if row is not None:
                row["route_preview"] = (f'quest-go {quest} {index} blob={marker["blob"]} preview=1'
                                        if in_map else None)
                relevant.append(row)
    zone_match = definition.get("zone_or_sort") == chart["id"]
    if not zone_match and not relevant:
        return None
    relevant.sort(key=lambda row: (row["distance_yards"] is None, row["distance_yards"] or 0, row["blob"]))
    return {"quest": quest, "title": definition.get("title"), "quest_status": state,
            "matched_by": "marker" if relevant else "quest_zone",
            "objectives": pending if not complete else [], "markers": relevant}


def _exploration(world, chart, field):
    zone, map_id = chart["id"], chart["map_id"]
    phase_charts = (world.phase_shift or {}).get("world_map_area_ids", ()) if world.map_id == map_id else ()
    variant = next((value for value in phase_charts if value in chart["chart_ids"]), chart["world_map_area_id"])
    try:
        return exploration.report(world, world.play.me(), field,
                                  [str(zone), f"map={map_id}", f"chart={variant}", "missing=1"])
    except location.DATA_ERRORS:
        return {"status": "unavailable", "world_map_area_id": variant}


def report(world, writer, field, args):
    if world.play.me() is None:
        raise ValueError("wait for the character")
    initial_map = world.map_id
    chart = _chart(world, args)
    discovery = world.quest_discovery
    active = world.play.quest_log()
    rewarded = getattr(world.play, "quest_rewarded", set())
    discovery.prime_quests(world, (*active, *sorted(rewarded)))
    quest_ids = tuple(active)
    markers = {}
    for start in range(0, len(quest_ids), 25):
        markers.update(discovery.lookup_marker_batch(world, writer, quest_ids[start:start + 25]))
    results = {key: [] for key in SECTIONS.values()}
    followups, unplaced = [], []
    snapshot = world.play.quest_log()
    for quest, entry in snapshot.items():
        definition = discovery.quests.get(quest, {})
        row = _eligible(world, quest, entry, definition, markers.get(quest, ()), chart)
        if row is not None:
            results[SECTIONS[row["quest_status"]]].append(row)
        elif definition.get("zone_or_sort", 0) <= 0 and not any(
                marker["area"] for marker in markers.get(quest, ())):
            unplaced.append(quest)
    ready = results["ready_to_turn_in"]
    ready_ids = [str(row["quest"]) for row in ready]
    turnins = {}
    turnin_status = "not_needed"
    if ready_ids:
        try:
            report_rows = quest_turnins.query(world, discovery, ready_ids)["quests"]
            turnins = {row["quest"]: row["targets"] for row in report_rows}
            turnin_status = "observed"
        except ValueError:
            turnin_status = "unconfirmed"
    for row in ready:
        row["turn_in_targets"] = turnins.get(row["quest"])

    chain_sources = {row["quest"]: "ready_to_turn_in" for row in ready}
    for quest in rewarded:
        definition = discovery.quests.get(quest, {})
        if quest not in snapshot and definition.get("zone_or_sort") == chart["id"]:
            chain_sources[quest] = "rewarded_in_session"
    continuations = {quest: discovery.quests.get(quest, {}).get("next_quest") for quest in chain_sources}
    discovery.prime_quests(world, {quest for quest in continuations.values() if quest})
    for first, next_quest in sorted(continuations.items()):
        if not next_quest:
            continue
        previous = discovery.quests[first]
        followups.append({"from_quest": first, "from_title": previous["title"], "after": chain_sources[first],
                          "quest": next_quest, "title": discovery.quests.get(next_quest, {}).get("title"),
                          "observed_status": world.play.quest_status(next_quest),
                          "inspect_command": f"quest-info {next_quest}"})
    coverage = sorted(set(snapshot) - markers.keys())
    map_changed = world.map_id != initial_map or world.play.pending_worldport is not None
    return {**location.chart_summary(world.client_catalog, chart), **results,
            "status": "partial" if coverage or turnin_status == "unconfirmed" or map_changed else "ok",
            "unplaced_quests": sorted(unplaced), "unconfirmed_marker_quests": coverage,
            "turn_in_status": turnin_status, "followups": followups,
            "exploration": _exploration(world, chart, field)}


def execute(world, writer, field, args):
    emit_data(world, "quest_region", report(world, writer, field, args))
