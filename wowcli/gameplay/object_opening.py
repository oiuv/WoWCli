"""Use visible world objects and confirm loot and quest changes."""

import math
import struct
import time

from wowcli.gameplay import inventory, npc_approach, quest_items
from wowcli.session import emit_data


# The standard client can use some opening spells without a spellbook entry.
# Do not automatically cast profession abilities or quest-specific spells.
OPENING_SPELLS = (3365, 6478, 21651, 22810, 6477, 6247, 61437, 21288, 6246)


def execute(world, args, positional, options, timeout, stuck, quest):
    """Approach a chosen game object and distinguish loot from other changes."""
    if len(positional) != 1 or not 0 < int(positional[0]) < 1 << 32:
        raise ValueError("usage: use-go ENTRY [guid=GUID] [loot=0|1] [quest=ID] [wait=S]")
    entry = int(positional[0])
    guid = npc_approach.exact_guid(args, options)
    radius = float(options.get("range", 3))
    wait = float(options.get("wait", 2))
    if not math.isfinite(radius) or radius <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError("range must be positive and wait non-negative")
    if options.get("loot", "1") not in ("0", "1", ""):
        raise ValueError("expected loot=0 or loot=1")
    auto_loot = options.get("loot", "1") == "1"
    play = world.play
    definition = world.quest_discovery.quest(world, quest) if quest else None

    def progress():
        return quest_items.snapshot(world, quest, definition) if definition and definition.get("found") else None

    def fresh(obj):
        return obj.guid not in play.used_go or time.time() - play.used_go[obj.guid] > 60

    obj = play.goto_object("use-go", args, entry, ("go",), radius, timeout, stuck, quest=quest,
                           pred=fresh if guid is None else None, target_guid=guid)
    if obj is None:
        play.stuck("use-go", args, f"target-gone entry={entry}", quest)
    before = inventory.carried_counts(play)
    previous = progress()
    play.use_gameobject(obj, wait)
    status, count, sources = collect_loot(world, obj, auto_loot=auto_loot)
    after = inventory.carried_counts(play)
    deltas = [{"entry": key, "count_delta": after[key] - before[key]}
              for key in sorted(before.keys() | after.keys()) if key and before[key] != after[key]]
    current = progress()
    changed = previous != current if previous is not None else None
    if status == "unconfirmed" and changed:
        status = "quest_progress"
    emit_data(world, "object_use_result", {
        "entry": entry, "guid": str(obj.guid), "status": status, "auto_loot": auto_loot,
        "loot_sources": [str(source) for source in sorted(sources)], "slots_taken": count,
        "item_deltas": deltas, "quest": quest, "quest_before": previous, "quest_after": current,
        "quest_progress_changed": changed,
    })
    play.ok("use-go", args, f"guid={obj.guid} looted={count} quest={play.quest_state_str(quest)} "
                            f"changed={int(bool(deltas or changed))} status={status}")


def collect_loot(world, obj, *, auto_loot, priority_entry=None):
    """Only auto-loot a complete set of windows from this object."""
    state = world.loot_state
    if state.pending_windows:
        world.play._wait(lambda: not state.pending_windows, 1.0)
    sources = {window["source_guid"] for window in state.windows.values()}
    count = 0
    if state.pending_windows:
        status = "loot_pending"
    elif sources and sources != {obj.guid}:
        status = "other_source"
    elif sources and auto_loot:
        count = world.loot_all(0.0, priority_entry=priority_entry)
        status = "looted" if count else "loot_checked"
    elif sources:
        status = "loot_open"
    else:
        status = "unconfirmed"
    return status, count, sources


def candidates(world, entry):
    player = world.play
    previous = player.open_spell_ok.get(entry)
    if previous in OPENING_SPELLS:
        yield previous, "previous_loot"

    info = world.quest_discovery.game_object(world, entry) or {}
    lock_id = info.get("lock_id")
    try:
        matching = world.client_catalog.opening_spells(lock_id) if lock_id else set()
    except (OSError, ValueError, struct.error):
        matching = set()
    choices = [spell for spell in OPENING_SPELLS if spell in matching]
    # Preserve the old known-first order when the client lacks a matching row.
    for spell in sorted(choices or OPENING_SPELLS, key=lambda value: value not in player.known_spells):
        if spell != previous:
            yield spell, "lock" if choices else "fallback"


def open_for_loot(world, obj, timeout):
    player = world.play
    windows = world.loot_state.windows
    for spell, source in candidates(world, obj.entry):
        # The template query can pump a late loot reply or an object removal.
        if windows or obj.guid not in player.objs:
            return
        started = time.time()
        world.cast(spell, obj.guid)
        emit_data(world, "object_open_cast", {"guid": str(obj.guid), "entry": obj.entry,
                                              "spell_id": spell, "source": source})

        def failed():
            return any(t >= started and s == spell for t, s, _ in player.cast_fail)

        if not player._wait(lambda: windows or failed() or player.spell_seen_t >= started, 1.0):
            continue
        if not windows and not failed():
            player._wait(lambda: windows or failed(), timeout)
        if windows:
            if any(window["source_guid"] == obj.guid for window in windows.values()):
                player.open_spell_ok[obj.entry] = spell
            return
