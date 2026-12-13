"""Collect an item up to a requested carried count from creatures or world objects."""

import math
import time

from wowcli.gameplay import loot, object_opening, world_view
from wowcli.session import ActionDeadlineExceeded, GameplayStopped, emit_data


def _objects(world, args, options, collection, goal, entry, timeout, stuck, quest):
    item = collection.entry
    play = world.play
    radius = float(options.get("range", 3))
    wait = float(options.get("wait", 15))
    use_wait = float(options.get("usewait", 2.5))
    if not math.isfinite(radius) or radius <= 0 or not all(math.isfinite(t) and t >= 0 for t in (wait, use_wait)):
        raise ValueError("range must be positive and waits non-negative")

    def available(obj):
        return ("not_selectable" not in world_view.interaction_blocks(obj.go_flags)
                and (obj.guid not in play.used_go or time.time() - play.used_go[obj.guid] > 90))

    last_count, last_progress = play.item_count(item), time.monotonic()
    world.check_action_budget()
    play._ensure_hunter_pet("collect")
    while play.item_count(item) < goal:
        world.check_action_budget()
        if play.is_dead():
            play.corpse_run("collect", args, quest)
        count = play.item_count(item)
        if count != last_count:
            last_count, last_progress = count, time.monotonic()
        elif time.monotonic() - last_progress > stuck * 6:
            play.stuck("collect", args, f"no-item-progress have={count}", quest)

        # A guarded chest cannot be opened safely until the attackers are gone.
        for _ in range(10):
            attackers = play.attackers()
            if not attackers or play.is_dead():
                break
            play.fight("collect", args, play.pick_attacker(attackers).guid, stuck, quest)
        if play.is_dead():
            continue
        if play.item_count(item) >= goal:
            break
        obj = play.goto_object("collect", args, entry, ("go",), radius, timeout, stuck, quest=quest,
                               wait_s=wait, pred=available)
        world.check_action_budget()
        play.use_gameobject(obj, use_wait)
        try:
            status, _, _ = object_opening.collect_loot(world, obj, auto_loot=True, collection=collection)
        except loot.CollectionBlocked:
            play.used_go.pop(obj.guid, None)
            raise
        if status in ("other_source", "loot_pending"):
            play.stuck("collect", args, f"{status} guid={obj.guid}", quest)
        if status == "unconfirmed":
            play.used_go.pop(obj.guid, None)  # Retry an interrupted opening.
        if play.item_count(item) < goal:
            world.pump(0.5)


def execute(world, args, positional, options, stuck, quest, rest_limit):
    if len(positional) != 1 or ("from" in options) == ("go" in options):
        raise ValueError("usage: collect ITEM_ENTRY count=N from=ENTRY|go=ENTRY [quest=ID] [loot=all|target] [timeout=S]")
    item = int(positional[0])
    goal = int(options.get("count", 1))
    source = "from" if "from" in options else "go"
    entry = int(options[source])
    if not 0 < item < 1 << 32 or not 0 < entry < 1 << 32 or goal <= 0:
        raise ValueError("collect needs positive item and source IDs and a positive count")
    timeout = float(options.get("timeout", 1200))
    if not math.isfinite(timeout) or timeout < 0:
        raise ValueError("collect timeout must be finite and non-negative")
    play = world.play
    collection = loot.CollectionLoot(item, options.get("loot", "all"))
    initial = play.item_count(item)

    def report(status, reason=None, *, rejected=None):
        count = play.item_count(item)
        emit_data(world, "collect_result", {
            "status": status, "reason": reason, "item_id": item, "quest": quest, "rejected_drop": rejected,
            "source_kind": "unit" if source == "from" else "go", "source_entry": entry,
            "loot_policy": collection.policy,
            "initial_count": initial, "requested_count": goal, "count": count,
            "count_delta": count - initial, "remaining": max(0, goal - count),
        })

    try:
        if initial < goal and source == "from":
            play.kill_loop("collect", args, entry, lambda _: play.item_count(item) >= goal, True,
                           timeout, stuck, quest, progress_fn=lambda: play.item_count(item), rest_limit=rest_limit,
                           collection=collection)
        elif initial < goal:
            with world.action_budget(timeout):
                _objects(world, args, options, collection, goal, entry, timeout, stuck, quest)
        if play.item_count(item) < goal:
            play.stuck("collect", args, f"have={play.item_count(item)} need={goal}", quest)
    except loot.CollectionBlocked as exc:
        if play.item_count(item) < goal:
            reason = exc.item["inventory_reason"]
            report("stopped", reason, rejected=exc.item)
            play.stuck("collect", args, f"{reason} item={item} have={play.item_count(item)} need={goal}", quest)
    except ActionDeadlineExceeded:
        if play.item_count(item) < goal:
            play.stop_automatic_combat()
            reason = f"timeout have={play.item_count(item)} need={goal}"
            report("timed_out", reason)
            play.stuck("collect", args, reason, quest)
    except GameplayStopped as stop:
        reason = stop.details["reason"]
        report("timed_out" if reason.startswith("timeout") else "stopped", reason)
        raise
    report("reached")
    play.ok("collect", args, f"have={play.item_count(item)} quest={play.quest_state_str(quest)}")
