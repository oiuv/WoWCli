"""Use quest source items and discover quests offered by carried items."""

import math
import time

from wowcli.gameplay import inventory, item_use, npc_approach, quest_acceptance, quest_progress
from wowcli.session import ActionDeadlineExceeded, emit_data


COMMANDS = {"quest-item", "quest-use"}
APPROACH_TIMEOUT = 300.0
CREDIT_GRACE = 1.5
STARTER_STATES = {"all", "none", "incomplete", "complete", "failed", "rewarded"}
STARTER_USAGE = "usage: quest-starters [state=all|none|incomplete|complete|failed|rewarded] [limit=1..50] [titles=0|1]"


def describe(world, quest):
    player = world.play
    quest_status = player.quest_status(quest)
    result = {"quest": quest, "quest_status": quest_status}
    if quest_status not in {"incomplete", "complete"}:
        return dict(result, status="quest_failed" if quest_status == "failed" else "not_in_log"), None

    definition = world.quest_discovery.quest(world, quest)
    if definition is None:
        return dict(result, status="quest_unconfirmed"), None
    result["title"] = definition["title"]
    entry = definition.get("source_item")
    if not entry:
        return dict(result, status="no_source_item"), definition

    found = player.find_item(entry)
    count = player.item_count(entry)
    if found is None:
        item = inventory.describe_item(world, 0, entry, count)
        item.update(guid=None, bag=None, slot=None)
        result.update(status="item_missing", item=item)
    else:
        bag, slot, guid = found
        item = inventory.describe_item(world, guid, entry, count)
        item.update(bag=bag, slot=slot)
        result.update(status="ready", item=item)
    return result, definition


def _accept_from_item(world, item, quest):
    play = world.play
    if play.is_dead():
        raise ValueError("the player must be alive to accept a quest")
    if item not in play.inventory():
        return {"status": "inventory_changed"}

    def settled():
        return play.quest_invalid is not None or play.quest_status(quest) in quest_acceptance.IN_LOG

    def offered():
        return (quest_acceptance.matches(play.quest_details, item[2], quest)
                or quest_acceptance.matches(play.request_items, item[2], quest))

    play.quest_invalid = play.quest_details = play.request_items = None
    stage = "query"
    play.questgiver_query(item[2], quest)
    play._wait(lambda: settled() or offered(), 5.0)
    if not settled() and offered():
        if item not in play.inventory():
            return {"status": "inventory_changed"}
        stage = "accept"
        world.quest_accept(quest, item[2])
        play._wait(settled, 8.0)

    if play.quest_status(quest) in quest_acceptance.IN_LOG:
        return {"status": "accepted", "stage": stage}
    if play.quest_invalid is not None:
        return dict(quest_acceptance.rejection(play.quest_invalid[1]), stage=stage)
    return {"status": "unconfirmed", "stage": stage}


def _starter_rows(player, records, state):
    rows, unresolved = [], set()
    for bag, slot, guid, entry, count in player.inventory():
        template = records.get(entry)
        if template is None:
            unresolved.add(entry)
            continue
        quest = template.start_quest
        if not quest:
            continue
        quest_status = player.quest_status(quest)
        if state in ("all", quest_status):
            rows.append({"quest": quest, "quest_status": quest_status,
                         "item": {"entry": entry, "name": template.name, "guid": str(guid),
                                  "bag": bag, "slot": slot, "count": count}})
    return rows, unresolved


def starters(world, writer, args, options):
    if len(args) != len(options) or options.keys() - {"state", "limit", "titles"}:
        raise ValueError(STARTER_USAGE)
    state, titles = options.get("state", "all"), options.get("titles", "1")
    raw_limit = options.get("limit", "20")
    if (state not in STARTER_STATES or titles not in ("0", "1")
            or not raw_limit.isdecimal() or len(raw_limit) > 2 or not 1 <= int(raw_limit) <= 50):
        raise ValueError(STARTER_USAGE)
    limit = int(raw_limit)
    player = world.play
    if player.me() is None:
        raise ValueError("player state has not arrived yet")

    templates = world.item_templates
    templates.fetch(world, writer, [(guid, entry) for _, _, guid, entry, _ in player.inventory()],
                    allow_missing=True)
    rows, unresolved = _starter_rows(player, templates.records, state)
    if titles == "1" and rows:
        world.quest_discovery.prime_quests(world, [row["quest"] for row in rows[:limit]])
        # Inventory updates and quest progress can arrive while querying titles.
        rows, unresolved = _starter_rows(player, templates.records, state)

    page = rows[:limit]
    for row in page:
        definition = world.quest_discovery.quests.get(row["quest"], {}) if titles == "1" else {}
        row.update(title=definition.get("title"), min_level=definition.get("min_level"))
    result = {"status": "partial" if unresolved else "ok", "state": state,
              "matched": len(rows), "limit": limit, "starters": page,
              "unresolved_item_entries": sorted(unresolved)}
    emit_data(world, "quest_starters", result)
    return result


def from_item(world, writer, args, options):
    """Only a matching accept=QUEST_ID may open an auto-accepting giver."""
    accept = options.get("accept")
    if (len(args) not in (1, 2) or options.keys() - {"accept"}
            or (accept is not None and (not accept.isdecimal() or int(accept) <= 0))):
        raise ValueError("usage: quest-from-item ENTRY|ITEM_GUID or BAG SLOT [accept=QUEST_ID]")
    play = world.play
    item = inventory.find_carried(play, args, allow_entry=True)
    bag, slot, guid, entry, count = item
    world.item_templates.fetch(world, writer, [(guid, entry)])
    template = world.item_templates.records[entry]
    quest = template.start_quest
    if accept is not None and int(accept) != quest:
        raise ValueError("the selected item does not start that quest, preview it with quest-from-item")
    result = {"item": {"entry": entry, "guid": str(guid), "name": template.name, "bag": bag, "slot": slot,
                       "count": count}, "quest": quest or None}
    if not quest:
        result["status"] = "not_a_starter"
    else:
        detail = world.quest_discovery.quest(world, quest)
        if not detail or not detail["found"]:
            result["status"] = "quest_unavailable"
        else:
            result.update(title=detail["title"], summary=detail["summary"], min_level=detail["min_level"],
                          source_item=detail["source_item"] or None,
                          required_for_objective=any(o["type"] == 1 and o["object"] == entry for o in detail["objectives"]))
            if play.quest_status(quest) in (*quest_acceptance.IN_LOG, "failed"):
                result["status"] = "already_in_log"
            elif accept is None:
                result["status"] = "preview"
            else:
                result.update(_accept_from_item(world, item, quest))
        result["quest_status"] = play.quest_status(quest)
    result["item"]["remaining_count"] = next((r[4] for r in play.inventory() if r[2] == guid), 0)
    emit_data(world, "quest_from_item", result)


def execute(world, verb, args, options, raw):
    if verb == "quest-item":
        if len(args) != 1 or options:
            raise ValueError("usage: quest-item QUEST_ID")
    elif not args or len(raw) != len(args) + len(options):
        raise ValueError("expected quest-use QUEST_ID with at most one value per option")

    quest = int(args[0])
    if not 1 <= quest <= 0xFFFFFFFF:
        raise ValueError("quest ID is out of range")
    if world.play.me() is None:
        raise ValueError("player state has not arrived yet")
    if item_use.approaches_object(options):
        return _guided(world, quest, args, options, raw)
    if len(args) > 2 or options.keys() - {"at", "timeout"} or (len(args) == 2 and "at" in options):
        raise ValueError("usage: quest-use QUEST_ID [NAME_OR_GUID|self|at=X,Y,Z] [timeout=SECONDS]")

    result, definition = describe(world, quest)
    if verb == "quest-item":
        emit_data(world, "quest_item", result)
        return
    if result["status"] != "ready":
        emit_data(world, "quest_use_result", result)
        return

    timeout = float(options.get("timeout", 8))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    target, dest = item_use.resolve_use(world, args[1] if len(args) == 2 else None, options.get("at"))
    _use(world, result, definition, target, dest, timeout)


def _guided(world, quest, args, options, raw):
    allowed = {"on", "at", "guid", "range", "aura", "without-aura", "timeout", "wait"}
    if len(args) != 1 or options.keys() - allowed or ("on" in options and "at" in options):
        raise ValueError("usage: quest-use QUEST_ID on=npc:ENTRY|go:ENTRY [guid=GUID] [range=R]")
    spec = options.get("on", options.get("at"))
    kind, _, entry = spec.partition(":")
    if kind not in ("npc", "go") or not entry.isdecimal():
        raise ValueError("expected npc:ENTRY or go:ENTRY for a quest item")
    timeout = float(options.get("timeout", APPROACH_TIMEOUT))
    wait = float(options.get("wait", 8))
    if not all(math.isfinite(n) and n > 0 for n in (timeout, wait)):
        raise ValueError("wait and timeout must be finite and positive")
    aura = item_use.parse_aura_filter(raw, options)
    requested = npc_approach.exact_guid(raw, options)
    with npc_approach.interaction_budget(world, "quest-use", raw, [entry], options, quest=quest):
        result, definition = describe(world, quest)
        if result["status"] != "ready":
            emit_data(world, "quest_use_result", result)
            return
        if world.play.is_dead():
            raise ValueError("the player must be alive to use a quest item")
        item = result["item"]
        result["quest_before"] = quest_progress.snapshot(world, quest, definition)
        target, dest = item_use.approach(world, raw, options, timeout, 30, quest, item["entry"],
                                         aura, requested, verb="quest-use")
        if requested:
            result["approach_guid"] = str(requested)
        if aura:
            result["aura_filter"] = {"spell_id": aura[0], "without": aura[1]}
        # Walking pumps world updates. Do not use a different stack or a stale quest.
        arrival = quest_progress.snapshot(world, quest, definition)
        result["approach_progress_changed"] = arrival != result["quest_before"]
        if target is None and dest is None:
            result.update(status="target_changed", sent=False)
        elif arrival["status"] != result["quest_status"]:
            result.update(status="quest_changed", sent=False)
        elif world.play.find_item(item["entry"]) != (item["bag"], item["slot"], int(item["guid"])):
            result.update(status="inventory_changed", sent=False)
        else:
            if result["approach_progress_changed"]:
                result["quest_on_arrival"] = arrival
            world.check_action_budget()
            return _use(world, result, definition, target, dest, wait, arrival)
        _report(world, result, arrival)


def _report(world, result, after):
    result.update(quest_after=after, quest_status=after["status"],
                  quest_progress_changed=result["quest_before"] != after)
    emit_data(world, "quest_use_result", result)


def _use(world, result, definition, target, dest, timeout, before=None):
    quest = result["quest"]
    if world.play.is_dead():
        raise ValueError("the player must be alive to use a quest item")

    if before is None:
        before = result["quest_before"] = quest_progress.snapshot(world, quest, definition)
    item = result["item"]
    deadline = time.monotonic() + timeout
    cast = item_use.confirm(world, item["bag"], item["slot"], int(item["guid"]), item["entry"],
                            deadline=deadline, target_guid=target, dest=dest)
    result.update(status=cast["status"], sent=cast["sent"], target_guid=str(target) if target is not None else None,
                  destination=dest, item_use=cast)
    # A periodic effect can credit the quest a tick after the item cast.
    remaining = min(CREDIT_GRACE, deadline - time.monotonic())
    if (cast["status"] == "executed" and not cast.get("budget_expired") and remaining > 0
            and quest_progress.snapshot(world, quest, definition) == before):
        try:
            world.play._wait(lambda: quest_progress.snapshot(world, quest, definition) != before, remaining,
                             step=min(0.1, remaining))
        except ActionDeadlineExceeded:
            # The walk and use share an outer timeout. Keep the confirmed cast.
            pass
    _report(world, result, quest_progress.snapshot(world, quest, definition))
