"""Resume a manually chosen quest from current realm observations."""

from wowcli.gameplay import play_notes, quest_turnins
from wowcli.gameplay.quest_map import describe_marker
from wowcli.gameplay.quest_progress import quest_objectives
from wowcli.session import emit_data


COMMAND = "quest-focus"
USAGE = "usage: quest-focus set QUEST_ID | show | clear"


def report(world, writer, quest):
    discovery = world.quest_discovery
    discovery.prime_quests(world, [quest])
    definition = discovery.quests.get(quest, {})
    state = world.play.quest_status(quest)
    log_entry = world.play.quest_log().get(quest)
    objectives = quest_objectives(world, definition, log_entry, state) if log_entry else []
    result = {"quest": quest, "title": definition.get("title"), "quest_status": state,
              "completion_history_observed": world.quest_progress.completed(quest) is not None,
              "objectives": objectives, "turn_in_targets": None, "followup": None, "markers": []}
    if state == "complete":
        try:
            result["turn_in_targets"] = quest_turnins.query(world, discovery, [str(quest)])["quests"][0]["targets"]
        except ValueError:
            pass
    next_quest = definition.get("next_quest")
    if next_quest and state in {"complete", "rewarded"}:
        discovery.prime_quests(world, [next_quest])
        result["followup"] = {"quest": next_quest, "title": discovery.quests.get(next_quest, {}).get("title"),
                              "quest_status": world.play.quest_status(next_quest),
                              "inspect_command": f"quest-info {next_quest}"}
    if state in {"incomplete", "complete"}:
        pending = {row["id"] for row in objectives if row["complete"] is not True}
        reply = discovery.lookup_marker_batch(world, writer, [quest])
        result["marker_status"] = "observed" if quest in reply else "unconfirmed"
        for marker in reply.get(quest, ()):
            index = marker["objective_index"]
            if state == "complete" and index != -1 or state == "incomplete" and (
                    index < 0 or objectives and marker["objective"] not in pending):
                continue
            row = describe_marker(marker, world.map_id, world.pos)
            if row is not None:
                row["preview_command"] = (f'quest-go {quest} {index} blob={marker["blob"]} preview=1'
                                          if marker["map"] == world.map_id else None)
                result["markers"].append(row)
        result["markers"].sort(key=lambda row: (row["distance_yards"] is None,
                                                row["distance_yards"] or 0, row["blob"]))
    return result


def execute(world, writer, cli, args):
    if args in ([], ["show"]):
        saved = play_notes.access(world, cli, COMMAND, "show", COMMAND)
        result = dict(report(world, writer, saved["slots"]["quest"]), status="focused") if saved["status"] == "ok" else {
            "status": "not_set"}
    elif args == ["clear"]:
        saved = play_notes.access(world, cli, COMMAND, "delete", COMMAND)
        result = {"status": "cleared" if saved["status"] == "deleted" else "not_set"}
    elif len(args) == 2 and args[0] == "set" and args[1].isdecimal() and 0 < int(args[1]) <= 0xFFFFFFFF:
        quest = int(args[1])
        view = report(world, writer, quest)
        if view["title"] is None and view["quest_status"] == "none":
            raise ValueError("quest could not be verified, try quest-info QUEST_ID")
        play_notes.access(world, cli, COMMAND, "save", COMMAND, {"quest": quest}, replace=True)
        result = dict(view, status="saved")
    else:
        raise ValueError(USAGE)
    emit_data(world, "quest_focus", result)
