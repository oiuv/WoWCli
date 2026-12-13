"""Confirm creature deaths and fight a designated target without selecting a replacement."""

from wowcli.session import emit_data


_USAGE = "usage: kill ENTRY guid=GUID [count=1] [loot=1] [timeout=SECONDS]"


def parse_guid(args, positional, options):
    if "guid" not in options:
        return None
    if len(positional) != 1 or sum(arg.startswith("guid=") for arg in args) != 1:
        raise ValueError(_USAGE)
    try:
        entry = int(positional[0])
        guid = int(options["guid"], 0)
        count = int(options.get("count", "1"))
    except ValueError:
        raise ValueError(_USAGE) from None
    if not (0 < entry < 1 << 32 and 0 < guid < 1 << 64 and count == 1):
        raise ValueError(_USAGE)
    return guid


def unavailable(play, entry, guid):
    if play.is_dead():
        return "died"
    if play.pending_worldport is not None or play.w.pos is None:
        return "character_unavailable"
    obj = play.objs.get(guid)
    if obj is None:
        return "gone"
    if obj.kind != "unit" or obj.entry != entry:
        return "target_mismatch"
    if not obj.alive():
        return "already_dead"
    if obj.position() is None:
        return "position_unknown"
    if not obj.attackable():
        return "not_attackable"
    if obj.tapped_by_other():
        return "tapped"
    if play.too_strong(obj):
        return "too_strong"
    return None


def observe_fight(play, verb, args, target, stuck_s, quest, *, abort_fn=None):
    """A temporary summon can leave visibility before the next health check."""
    world = play.w
    start_map, since = world.map_id, world.combat_log.sequence
    guid, entry = target.guid, target.entry
    result = play.fight(verb, args, guid, stuck_s, quest, abort_fn=abort_fn)
    if (result in ("gone", "abort") and guid not in play.objs and world.map_id == start_map
            and play.pending_worldport is None and world.combat_log.kill_since(entry, guid, since)):
        return "dead"
    return result


def engage(play, args, entry, guid, stuck_s, quest):
    # Getting off a vehicle or calling a pet may have consumed object updates.
    if reason := unavailable(play, entry, guid):
        return reason
    target = play.objs[guid]
    world = play.w
    start_map = world.map_id

    def changed():
        return (world.map_id != start_map or play.pending_worldport is not None
                or play.objs.get(guid) is not target or target.entry != entry or target.position() is None)

    outcome = observe_fight(play, "kill", args, target, stuck_s, quest, abort_fn=changed)
    world.attack_stop()
    return "gone" if outcome == "abort" else outcome


def report(world, entry, guid, status, kills=0, *, since=None):
    event = world.combat_log.kill_since(entry, guid, since) if kills and since is not None else None
    killer = event["source_guid"] if event else None
    emit_data(world, "kill_result", {"entry": entry, "guid": str(guid), "status": status, "kills": kills,
                                      "killer_guid": killer})
    return kills
