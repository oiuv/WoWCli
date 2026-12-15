"""Process a carried item with Disenchanting, Prospecting or Milling."""

import math
from dataclasses import dataclass
from time import monotonic

from wowcli.gameplay import inventory, loot, professions
from wowcli.session import emit_data


@dataclass(frozen=True)
class Process:
    spell: int
    skill: int
    cost: int
    loot_type: int
    item_flag: int = 0


COMMANDS = {
    "disenchant": Process(13262, 333, 1, 4),
    "prospect": Process(31252, 755, 5, 7, 0x00040000),
    "mill": Process(51005, 773, 5, 8, 0x20000000),
}


def _skill_rank(player, field, skill):
    return next((row["rank"] for row in professions.skill_ranks(player.me(), field, effective=True)
                 if row["skill_id"] == skill), 0)


def _status(world, process, picked, template, base, rank):
    if process.spell not in world.play.known_spells:
        return "spell_not_known"
    if template is None or (not process.item_flag and base is None):
        return "item_data_unavailable"
    if process.item_flag:
        if not template.flags & process.item_flag:
            return "invalid_item"
        if rank < template.required_skill_rank:
            return "skill_too_low"
    elif base.item_class not in (2, 4) or not 2 <= template.quality <= 4:
        return "invalid_item"
    if picked[4] < process.cost:
        return "insufficient_stack"
    return "ready"


def _open_window(state, guid, process):
    return next((window for window in state.windows.values()
                 if (window["source_guid"], window["loot_type"]) == (guid, process.loot_type)), None)


def _cast(world, player, guid, process, deadline, result):
    state = world.loot_state
    state.request(guid)
    try:
        cast = world.casts.run(world, process.spell, None, max(0.0, deadline - monotonic()),
                               item_target=guid, check_cooldown=True)
        result["cast"] = cast
        if cast["status"] not in ("rejected", "cooldown"):
            player._wait(lambda: state.response is not None, max(0.0, deadline - monotonic()))
        return _open_window(state, guid, process)
    finally:
        if state.requested == guid:
            state.requested = None
            if state.source_guid == guid:
                state.source_guid = None


def _process(world, writer, process, picked, deadline, result):
    player, state = world.play, world.loot_state
    _, _, guid, entry, original_count = picked
    window = _open_window(state, guid, process)
    result["resumed"] = window is not None
    if player.is_dead() or picked not in player.inventory():
        return "target_changed"
    if state.pending_windows or state.requested is not None or (window is None and state.windows):
        return "loot_pending"
    if monotonic() >= deadline:
        return "timed_out"
    if window is None:
        window = _cast(world, player, guid, process, deadline, result)
        if window is None:
            cast_status = result["cast"]["status"]
            if cast_status in ("rejected", "cooldown"):
                return cast_status
            return "loot_rejected" if state.response == "rejected" else "unconfirmed"

    def consumed():
        count = next((row[4] for row in player.inventory() if row[2:4] == (guid, entry)), 0)
        return original_count - count

    result["loot_guid"] = str(window["loot_guid"])
    collection = loot.collect_processing_window(world, writer, window, deadline)
    result.update(collection)
    if collection["loot_status"] != "closed":
        result["consumed_count"] = consumed()
        return "loot_pending" if collection["loot_status"] == "open" else "unconfirmed"
    player._wait(lambda: consumed() == process.cost, max(0.0, deadline - monotonic()))
    result["consumed_count"] = consumed()
    if result["consumed_count"] != process.cost:
        return "unconfirmed"
    return "processed"


def execute(world, writer, skills_field, verb, args, positional, options):
    if (len(positional) not in (1, 2) or len(args) != len(positional) + len(options)
            or options.keys() - {"confirm", "timeout"} or options.get("confirm", "0") not in {"0", "1"}):
        raise ValueError(f"usage: {verb} ITEM_GUID | BAG SLOT [confirm=1] [timeout=SECONDS]")
    timeout = float(options.get("timeout", 12))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")
    deadline = monotonic() + timeout
    player = world.play
    if player.me() is None or player.is_dead():
        raise ValueError("the player must be alive and in the world")
    picked = inventory.find_carried(player, positional)
    bag, slot, guid, entry, count = picked
    process = COMMANDS[verb]
    confirmed = options.get("confirm") == "1"
    templates = world.item_templates
    templates.fetch(world, writer, [(guid, entry)], appearance=not process.item_flag, allow_missing=True,
                    timeout=max(0.0, deadline - monotonic()))
    template = templates.records.get(entry)
    rank = _skill_rank(player, skills_field, process.skill)
    status = _status(world, process, picked, template, templates.appearances.get(entry), rank)
    if _open_window(world.loot_state, guid, process) is not None:
        status = "ready"
    result = {"action": verb, "preview": not confirmed, "spell_id": process.spell, "skill_id": process.skill,
              "skill_rank": rank, "item_guid": str(guid), "item_id": entry,
              "name": template.name if template else None, "bag": bag, "slot": slot,
              "stack_count": count, "required_count": process.cost,
              "required_rank": template.required_skill_rank if template and process.item_flag else None,
              "consumed_count": 0, "products": []}
    if status == "ready" and confirmed:
        status = _process(world, writer, process, picked, deadline, result)
    emit_data(world, "material_processing", dict(result, status=status))
