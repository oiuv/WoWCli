"""Choose a basic object-opening spell for an ordinary loot interaction."""

import struct
import time

from wowcli.session import emit_data


# The standard client can use some opening spells without a spellbook entry.
# Do not automatically cast profession abilities or quest-specific spells.
OPENING_SPELLS = (3365, 6478, 21651, 22810, 6477, 6247, 61437, 21288, 6246)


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
