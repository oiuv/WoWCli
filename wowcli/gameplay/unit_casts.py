"""Read visible casts and channels without changing targets or stopping spells."""

import math
import struct

from wowcli.gameplay import targeting
from wowcli.session import emit_data


COMMANDS = {"cast-state", "nearby-casts"}


def _number(token, option):
    if not token.startswith(option + "="):
        raise ValueError(f"expected {option}=NUMBER")
    value = float(token.split("=", 1)[1])
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{option} must be finite and positive")
    return value


def _activity(world, unit, channel_spell):
    pending = world.play.cast_control.units
    activity = pending.get(unit.guid)
    if activity and activity.remaining_ms():
        if not (activity.resumed and activity.kind == "channel" and unit.u32(channel_spell) != activity.spell_id):
            return activity
    if activity:
        del pending[unit.guid]
    # A channel can begin before its caster enters view. The public field
    # does not tell us when the channel began or how long it will last.
    return unit.u32(channel_spell) or None


def _view(world, unit, activity, channel_target, channel_spell):
    if isinstance(activity, int):
        result = {"kind": "channel", "spell_id": activity, "remaining_ms": None,
                  "cast_sequence": None, "duration_ms": None, "source": "channel_field"}
        target = None
    else:
        result = activity.fields()
        result["source"] = ("resume_cast_bar" if activity.resumed else
                            "channel_start" if activity.kind == "channel" else "spell_start")
        if activity.kind == "channel" and activity.duration_ms == 0xFFFFFFFF:
            result.update(remaining_ms=None, duration_ms=None)
        target = activity.target_guid
    if result["kind"] == "channel" and unit.u32(channel_spell) == result["spell_id"]:
        target = unit.u64(channel_target) or target
    try:
        spell = world.client_catalog.lookup("spell", result["spell_id"])
    except (OSError, ValueError, struct.error):
        spell = None
    pos = unit.position()
    result.update(status="casting" if result["kind"] == "cast" else "channeling",
                  caster_guid=str(unit.guid), caster_entry=unit.entry, spell_name=spell["name"] if spell else None,
                  target_guid=str(target) if target and target != "0" else None,
                  distance=round(math.dist(world.pos, pos), 2) if world.pos and pos else None)
    return result


def _nearby(world, args, channel_target, channel_spell):
    if len(args) > 1:
        raise ValueError("usage: nearby-casts [range=YARDS]")
    radius = _number(args[0], "range") if args else None
    casts = []
    for unit in world.play.objs.values():
        if unit.guid == world.char_guid or unit.kind not in ("unit", "player"):
            continue
        active = _activity(world, unit, channel_spell)
        if not active:
            continue
        pos = unit.position()
        if radius is not None and (not world.pos or not pos or math.dist(world.pos, pos) > radius):
            continue
        casts.append(_view(world, unit, active, channel_target, channel_spell))
    casts.sort(key=lambda row: (row["remaining_ms"] is None, row["remaining_ms"], row["caster_guid"]))
    emit_data(world, "nearby_casts", {"casts": casts})


def watch(world, unit, channel_spell, timeout, *, match=None):
    guid = unit.guid

    def current():
        if guid == world.char_guid:
            return world.play.cast_control.active
        return _activity(world, unit, channel_spell)

    def matching():
        activity = current()
        return activity if activity is not None and (match is None or match(activity)) else None

    if timeout:
        world.play._wait(lambda: world.play.objs.get(guid) is not unit or matching() is not None, timeout, step=0.05)
    if world.play.objs.get(guid) is not unit:
        return None, "left_view"
    active = matching()
    if active is None:
        return None, "timed_out" if timeout else "no_cast_observed"
    return active, None


def execute(world, verb, args, channel_target, channel_spell):
    if verb == "nearby-casts":
        _nearby(world, args, channel_target, channel_spell)
        return
    unit, timeout = targeting.watch_args(world, args, "cast-state")
    active, status = watch(world, unit, channel_spell, timeout)
    if unit.guid == world.char_guid and status in (None, "no_cast_observed"):
        world.play.cast_control.execute(world, "cast-state", [])
        return
    result = ({"caster_guid": str(unit.guid), "status": status} if status
              else _view(world, unit, active, channel_target, channel_spell))
    emit_data(world, "cast_state", result)
