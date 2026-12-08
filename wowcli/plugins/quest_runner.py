"""Compose the built-in quest, navigation and combat commands."""

from wowcli.plugins import API_VERSION, Plugin, PluginCommand


PLUGIN_API_VERSION = API_VERSION
KILL_OBJECTIVE = 0


def _positive_id(value):
    identifier = int(value)
    if not 0 < identifier <= 0xFFFFFFFF:
        raise ValueError("quest and giver IDs must be positive")
    return identifier


def _observe(context, command, event):
    for item in context.run(command):
        if item["event"] == event:
            return item["fields"]["data"]
    raise ValueError(f"{command} did not produce {event}")


def _journal(context, quest):
    return _observe(context, f"quest-journal {quest}", "quest_journal")["quests"][0]


def _markers(context, quest, map_id):
    try:
        rows = _observe(context, f"quest-poi {quest}", "quest_poi")["markers"]
    except (ValueError, SystemExit):
        return []
    return [row for row in rows if row["map"] == map_id and row["points"]]


def _build_plan(context, quest):
    journal = _journal(context, quest)
    report = {"quest": quest, "title": journal["title"], "quest_status": journal["status"],
              "steps": [], "manual_objectives": []}
    if journal["status"] != "incomplete":
        report["status"] = {"complete": "ready_to_turn_in", "rewarded": "already_rewarded",
                            "failed": "failed"}.get(journal["status"], "not_active")
        return report

    player = _observe(context, "state", "player_state")
    if player["dead"]:
        report["status"] = "player_dead"
        return report
    markers = _markers(context, quest, player["map"])
    indices = {row["objective"]: row["objective_index"] for row in markers if row["objective_index"] >= 0}
    for objective in journal["objectives"]:
        if objective["complete"] is True:
            continue
        oid, entry = objective["id"], objective["object"]
        progress, required = objective["progress"], objective["amount"]
        if (objective["type"] != KILL_OBJECTIVE or entry <= 0 or progress is None
                or not 0 <= progress < required):
            report["manual_objectives"].append({"objective": oid, "target": entry, "reason": "unsupported_objective"})
            continue
        marker = indices.get(oid)
        if marker is None:
            nearby = _observe(context, f"nearby 75 kind=unit entry={entry}", "nearby")
            if not any(row["alive"] for row in nearby["objects"]):
                report["manual_objectives"].append({"objective": oid, "target": entry, "reason": "target_not_found"})
                continue
        report["steps"].append({"objective": oid, "entry": entry, "storage": objective["storage"],
                                "marker": marker, "current": progress, "required": required})
    if report["steps"]:
        report["status"] = "planned"
    elif report["manual_objectives"]:
        report["status"] = "manual_required"
    else:
        report["status"] = "awaiting_completion"
    return report


def _preview(context, report, giver):
    quest = report["quest"]
    try:
        player = _observe(context, "state", "player_state")
        if any(row["objective_index"] == -1 for row in _markers(context, quest, player["map"])):
            context.run(f"quest-go {quest}")
        report["reward_offer"] = _observe(context, f"quest-offer {giver} {quest}", "quest_offer")
    except (ValueError, SystemExit) as exc:
        report["preview_error"] = str(exc)


def plan(context, args):
    if len(args) != 1:
        raise ValueError("usage: plugin quest-runner plan QUEST_ID")
    return _build_plan(context, _positive_id(args[0]))


def run(context, args):
    if not 1 <= len(args) <= 2 or (len(args) == 2 and not args[1].startswith("giver=")):
        raise ValueError("usage: plugin quest-runner run QUEST_ID [giver=NPC_ENTRY]")
    quest = _positive_id(args[0])
    giver = _positive_id(args[1].split("=", 1)[1]) if len(args) == 2 else None
    report = _build_plan(context, quest)
    if report["status"] == "planned":
        _run_steps(context, report)
    if report["status"] == "ready_to_turn_in" and giver is not None:
        _preview(context, report, giver)
    return report


def _run_steps(context, report):
    quest = report["quest"]
    journal = _journal(context, quest)
    for step in report["steps"]:
        if journal["status"] != "incomplete":
            break
        objective = next(row for row in journal["objectives"] if row["id"] == step["objective"])
        current, required = objective["progress"], step["required"]
        if objective["complete"]:
            continue
        if current is None or not 0 <= current < required:
            report.update(status="incomplete", reason="objective_progress_unavailable")
            return
        try:
            if step["marker"] is not None:
                context.run(f"quest-go {quest} {step['marker']}")
            context.run(f"kill {step['entry']} count={required - current} quest={quest} "
                        f"until=obj:{quest}:{step['storage']}:{required} loot=1 timeout=120")
        except (ValueError, SystemExit) as exc:
            stopped = "action_stopped" if isinstance(exc, SystemExit) and exc.code == 3 else str(exc)
        else:
            stopped = None
        journal = _journal(context, quest)
        _refresh_steps(report, journal)
        latest = next(row for row in journal["objectives"] if row["id"] == step["objective"])
        if journal["status"] != "incomplete":
            break
        if latest["complete"] is not True:
            report.update(status="incomplete", reason=stopped or "objective_not_confirmed")
            return

    if journal["status"] == "incomplete" and all(row["complete"] for row in journal["objectives"]):
        context.run("wait 0.5")
        journal = _journal(context, quest)
    _refresh_steps(report, journal)
    report["status"] = {"complete": "ready_to_turn_in", "rewarded": "already_rewarded",
                        "failed": "failed", "none": "not_active"}.get(
        journal["status"], "manual_required" if report["manual_objectives"] else "awaiting_completion"
    )


def _refresh_steps(report, journal):
    report["quest_status"] = journal["status"]
    counters = {row["id"]: row["progress"] for row in journal["objectives"]}
    for step in report["steps"]:
        step["current"] = counters.get(step["objective"])


def create_plugin():
    return Plugin("quest-runner", {
        "plan": PluginCommand("plugin quest-runner plan QUEST_ID", plan),
        "run": PluginCommand("plugin quest-runner run QUEST_ID [giver=NPC_ENTRY]", run),
    })
