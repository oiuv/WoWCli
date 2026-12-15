"""Use the rogue's ordinary Pick Pocket spell on one visible creature."""

import math
from time import monotonic

from wowcli.gameplay import loot, spell_requirements, targeting
from wowcli.gameplay.transport_deck import interaction_distance
from wowcli.session import emit_data


SPELL = 921
PICKPOCKET_LOOT = 2
CREATURE_TYPES = {6, 7}  # Undead and humanoid.
REACH = 4.5
USAGE = "usage: pickpocket GUID|@target [loot=0|1] [preview=1] [timeout=SECONDS]"


def _stealth(world):
    requirements = spell_requirements.form_requirements(world, SPELL)
    if requirements["status"] in ("met", "none"):
        return True
    if requirements["status"] == "unmet":
        return False
    return None


def _eligible(obj):
    return obj is not None and obj.kind == "unit" and obj.alive() and obj.attackable() and obj.position() is not None


def _attempt(world, writer, money_field, args, target, current, deadline, auto_loot, result):
    play, state = world.play, world.loot_state
    if result["distance"] > REACH:
        if result["stealth"] is not True:
            return "stealth_unconfirmed"

        def position():
            obj = current()
            return obj.position() if obj is not None and _stealth(world) is True else None

        remaining = deadline - monotonic()
        if remaining <= 0:
            return "timed_out"
        outcome = play.walk_to(position, REACH, "pickpocket", args, timeout=remaining, stuck_s=10.0,
                               fail="return", require_path=True, stop_on_transfer=True)
        if outcome != "ok":
            if current() is None:
                return "target_unavailable"
            return "stealth_lost" if _stealth(world) is not True else "approach_failed"

    obj = current()
    if obj is None:
        return "target_unavailable"
    stealth = _stealth(world)
    if stealth is False:
        return "stealth_lost"
    if state.windows or state.pending_windows:
        return "loot_pending"
    if deadline <= monotonic():
        return "timed_out"
    if interaction_distance(world, obj) > REACH + .2:
        return "out_of_range"
    play.face(obj.position())
    state.request(target)
    try:
        cast = world.casts.run(world, SPELL, target, max(0., deadline - monotonic()), check_cooldown=True)
        result["cast"] = cast
        result["request_sent"] = cast["status"] != "cooldown"
        if cast["status"] == "rejected":
            return "cast_rejected"
        if cast["status"] == "cooldown":
            return "cooldown"

        play._wait(lambda: state.response == "rejected" or (state.windows and not state.pending_windows),
                   max(0., deadline - monotonic()))
        if world.play is not play or world.loot_state is not state:
            return "session_changed"
        if state.pending_windows:
            return "loot_pending"
        if not state.windows:
            return "loot_unavailable" if state.response == "rejected" else "unconfirmed"
        if any(window["source_guid"] != target or window["loot_type"] != PICKPOCKET_LOOT
               for window in state.windows.values()):
            return "different_loot_source"

        result["loot_source_guid"] = str(target)
        if not auto_loot:
            result["windows"] = state.snapshot(world)["windows"]
            return "loot_open"
        collected = loot.collect_all(world, writer, 0., money_field, keep_incomplete=True)
        result["loot"] = collected
        if collected["close_status"] == "open":
            return "loot_pending"
        if any(row["status"] == "taken" for row in collected["items"]) or collected["money"]["status"] == "taken":
            return "looted"
        return "empty"
    finally:
        if state.requested == target and not state.windows:
            state.clear_windows()


def execute(world, writer, money_field, args, positional, options):
    if (len(positional) != 1 or len(args) != len(positional) + len(options)
            or set(options) - {"loot", "preview", "timeout"}
            or options.get("preview", "1") != "1" or options.get("loot", "1") not in ("0", "1")):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", "20"))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")

    deadline = monotonic() + timeout
    target = targeting.resolve(world, positional[0])
    play, map_id, character = world.play, world.map_id, world.char_guid
    obj = play.objs.get(target)
    preview = "preview" in options
    auto_loot = options.get("loot", "1") == "1"
    result = {"target_guid": str(target) if target is not None else None, "spell_id": SPELL,
              "preview": preview, "auto_loot": auto_loot, "request_sent": False}

    def current():
        if (world.play is play and world.char_guid == character and world.map_id == map_id
                and world.pos is not None and play.me() is not None and not play.is_dead()
                and play.objs.get(target) is obj and _eligible(obj)):
            return obj
        return None

    def finish(status):
        existing = current()
        if existing is not None:
            result["distance"] = round(interaction_distance(world, existing), 2)
        if "stealth" in result and world.play is play:
            result["stealth"] = _stealth(world)
        emit_data(world, "pickpocket_result", dict(result, status=status))

    if current() is None:
        finish("target_unavailable")
        return
    entry = obj.entry
    result["entry"] = entry
    if SPELL not in play.known_spells:
        finish("spell_not_known")
        return
    template = world.quest_discovery.creature(world, entry) or {}
    if current() is None:
        finish("target_unavailable")
        return

    stealth = _stealth(world)
    distance = round(interaction_distance(world, obj), 2)
    creature_type = template.get("type")
    result.update(name=template.get("name"), creature_type=creature_type, stealth=stealth,
                  distance=distance, approach_needed=distance > REACH)
    if creature_type is not None and creature_type not in CREATURE_TYPES:
        finish("invalid_creature_type")
    elif stealth is False:
        finish("stealth_required")
    elif preview:
        finish("ready" if stealth is True else "stealth_unconfirmed")
    else:
        finish(_attempt(world, writer, money_field, args, target, current, deadline, auto_loot, result))
