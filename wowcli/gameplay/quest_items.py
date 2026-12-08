"""Use a quest's server-declared source item from the player's bags."""

import math

from wowcli.gameplay import inventory, item_use, quest_progress
from wowcli.session import emit_data


COMMANDS = {"quest-item", "quest-use"}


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


def snapshot(world, quest, definition):
    player = world.play
    active = player.quest_log().get(quest)
    return {
        "status": player.quest_status(quest),
        "objectives": [
            {"id": row["id"], "object": row["object"], "required": row["amount"],
             **quest_progress.objective_progress(row, active, player.known_spells)}
            for row in definition["objectives"]
        ],
    }


def execute(world, verb, args, options):
    if verb == "quest-item":
        if len(args) != 1 or options:
            raise ValueError("usage: quest-item QUEST_ID")
    elif (not 1 <= len(args) <= 2 or options.keys() - {"at", "timeout"}
          or (len(args) == 2 and "at" in options)):
        raise ValueError("usage: quest-use QUEST_ID [GUID|self|at=X,Y,Z] [timeout=SECONDS]")

    quest = int(args[0])
    if not 1 <= quest <= 0xFFFFFFFF:
        raise ValueError("quest ID is out of range")
    if world.play.me() is None:
        raise ValueError("player state has not arrived yet")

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
    target = None
    dest = None
    if len(args) == 2:
        target = world.char_guid if args[1] == "self" else world.resolve_target(args[1])
        obj = world.play.objs.get(target)
        if target != world.char_guid and (obj is None or obj.kind not in {"unit", "player", "go"}
                                          or obj.position() is None):
            raise ValueError("target GUID is outside the client's current view")
    if "at" in options:
        dest = tuple(map(float, options["at"].split(",")))
        if len(dest) != 3 or not all(math.isfinite(coord) for coord in dest):
            raise ValueError("expected finite X,Y,Z coordinates")
    if world.play.is_dead():
        raise ValueError("the player must be alive to use a quest item")

    before = snapshot(world, quest, definition)
    item = result["item"]
    cast = item_use.confirm(world, item["bag"], item["slot"], int(item["guid"]), item["entry"],
                            timeout=timeout, target_guid=target, dest=dest)
    after = snapshot(world, quest, definition)
    result.update(status=cast["status"], target_guid=str(target) if target is not None else None,
                  destination=dest, item_use=cast, quest_before=before, quest_after=after,
                  quest_progress_changed=before != after)
    emit_data(world, "quest_use_result", result)
