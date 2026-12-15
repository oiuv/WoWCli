"""Use a carried First Aid bandage on yourself or a visible group member."""

import math
import struct
from time import monotonic

from wowcli.gameplay import auras, consumables, inventory, item_use, spell_info, targeting
from wowcli.session import emit_data


RECENTLY_BANDAGED = 11196
USAGE = ("usage: bandage ITEM_GUID | BAG SLOT "
         "[target=NAME_OR_GUID|@party1|self] [confirm=1] [wait=first|end] [timeout=SECONDS]")


def _recently_bandaged(world, guid):
    for slot, (stamp, aura) in world.play.combat.auras.get(guid, {}).items():
        if aura["spell_id"] == RECENTLY_BANDAGED:
            return auras.reported_aura((slot, stamp, aura))
    return None


def _target(world, token, data):
    player = world.play
    guid = targeting.resolve(world, token)
    unit = player.objs.get(guid)
    if unit is None or unit.kind != "player":
        return None, "target_not_visible"
    data["target_guid"] = str(guid)
    if guid == world.char_guid:
        data["target_name"] = world.char_name
    else:
        group = world.party.group
        member = next((row for row in group["members"] if row["guid"] == str(guid)), None) if group else None
        if member is None:
            return None, "outside_group"
        data["target_name"] = member["name"]
    if not unit.alive():
        return None, "target_dead"
    data.update(target_health=unit.health, target_max_health=unit.max_health)
    recent = _recently_bandaged(world, guid)
    if recent:
        data["recently_bandaged"] = recent
        return None, "recently_bandaged"
    spell = data["spell_ids"][0]
    try:
        description = world.client_catalog.spell_details(spell) or {}
    except (OSError, ValueError, struct.error):
        description = {}
    result = spell_info.target_range(world, spell, unit, description.get("range"))
    data["range"] = result
    if result.get("friendly", {}).get("status") in ("too_far", "too_close"):
        return None, "out_of_range"
    return unit, "ready"


def _observe(world, unit, spell, mark, cast_sequence, previous_channel, deadline, wait_end):
    player, caster = world.play, world.char_guid
    target = unit.guid
    activity = None
    ticks = []
    recent = None

    def observed():
        nonlocal activity, ticks, recent
        if world.play is not player or world.char_guid != caster or player.objs.get(target) is not unit:
            return True
        control = player.cast_control
        if activity is None:
            activity = next((row for row in (control.active, control.ended_channel)
                             if row and row is not previous_channel and row.kind == "channel"
                             and row.matches(spell, cast_sequence)), None)
        recent = _recently_bandaged(world, target)
        ticks = [row for row in world.combat_log.events if row["sequence"] > mark
                 and row["type"] == "heal" and row["method"] == "periodic" and row["spell_id"] == spell
                 and row["source_guid"] == str(caster) and row["target_guid"] == str(target)]
        if activity and activity.outcome:
            return True
        return not wait_end and bool(recent and ticks)

    finished = player._wait(observed, max(0.0, deadline - monotonic()), step=0.05)
    channel_status = (activity.outcome or "channeling") if activity else "unconfirmed"
    if world.play is not player or world.char_guid != caster:
        status = "session_changed"
    elif player.objs.get(target) is not unit:
        status = "target_left_view"
    elif channel_status in ("interrupted", "superseded"):
        status = channel_status
    elif ticks:
        status = "healing_observed"
    elif recent:
        status = "applied"
    else:
        status = "effect_unconfirmed"
    return {"status": status, "channel_status": channel_status,
            "activity": activity.fields() if activity else None,
            "recently_bandaged": recent, "healing_events": ticks,
            "effective_healing": sum(row["effective_amount"] for row in ticks), "wait_timed_out": not finished}


def _use(world, unit, picked, data, deadline, wait_end):
    player = world.play
    if picked not in player.inventory() or player.objs.get(unit.guid) is not unit:
        return dict(data, status="target_changed")
    active = player.cast_control.active
    if active is not None:
        return dict(data, status="busy_casting", activity=active.fields())
    before = world.combat_log.sequence
    previous = player.cast_control.ended_channel
    bag, slot, guid, entry, _ = picked
    used = item_use.confirm(world, bag, slot, guid, entry, deadline=deadline, target_guid=unit.guid)
    result = dict(data, item_use=used, status=used["status"])
    if used["status"] in ("executed", "consumed"):
        result.update(_observe(world, unit, used.get("spell_id") or data["spell_ids"][0], before,
                               used.get("cast_sequence"), previous, deadline, wait_end))
    return result


def execute(world, writer, fields, args, positional, options):
    if (len(positional) not in (1, 2) or len(args) != len(positional) + len(options)
            or options.keys() - {"target", "confirm", "wait", "timeout"}
            or options.get("confirm", "0") not in ("0", "1") or options.get("wait", "first") not in ("first", "end")
            or not options.get("target", "self")):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", 12))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("bandage timeout must be finite and positive")
    deadline = monotonic() + timeout
    player = world.play
    if player.me() is None or player.is_dead():
        raise ValueError("the player must be alive and in the world")
    picked = inventory.find_carried(player, positional)
    _, _, guid, entry, _ = picked
    world.item_templates.fetch(world, writer, [(guid, entry)], appearance=True, allow_missing=True,
                               timeout=min(5.0, max(0.0, deadline - monotonic())))
    timers = player.combat.cooldown_snapshot(world.char_guid)
    data = consumables.describe(world, picked, *fields, timers)
    data["preview"] = options.get("confirm") != "1"
    if data.get("kind") == "bandage":
        if data["status"] == "ready":
            unit, data["status"] = _target(world, options.get("target", "self"), data)
            if unit is not None and data["status"] == "ready" and not data["preview"]:
                data = _use(world, unit, picked, data, deadline, options.get("wait") == "end")
    elif data["status"] != "item_data_unavailable":
        data["status"] = "not_bandage"
    emit_data(world, "bandage_result", data)
