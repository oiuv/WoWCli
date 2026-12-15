"""Place a monk spirit and confirm a server-driven exchange of positions."""

import math
import time

from wowcli.session import emit_data


PLACE = 101643
TRANSFER = 119996
SPIRIT_ENTRY = 54569
RANGE_YARDS = 40.0
LANDING_TOLERANCE = 2.0
DEFAULT_TIMEOUT = 10.0
USAGE = "usage: transcendence [place|transfer] [preview=1] [timeout=SECONDS]"


def _owned(world, owner_field):
    return [obj for obj in world.play.objects_of(SPIRIT_ENTRY, ("unit",))
            if obj.u64(owner_field) == world.char_guid and obj.alive()]


def _distance(world, me, spirit):
    return max(0.0, math.dist(world.pos, spirit.position()) - me.combat_reach - spirit.combat_reach)


def _describe(world, me, spirit):
    return {"guid": str(spirit.guid), "position": spirit.position(),
            "distance_yards": round(_distance(world, me, spirit), 2)}


def _run(world, action, owner_field, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    spell = PLACE if action == "place" else TRANSFER
    result = {"action": action, "spell_id": spell, "preview": preview, "request_sent": False,
              "map_id": map_id, "range_yards": RANGE_YARDS}
    me = play.me()
    if (me is None or world.pos is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    spirits = _owned(world, owner_field)
    spirit = spirits[0] if len(spirits) == 1 else None
    result["spirit"] = _describe(world, me, spirit) if spirit is not None else None
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if action != "place":
        if spirit is None:
            return dict(result, status="spirit_unconfirmed" if spirits else "no_visible_spirit")
        if _distance(world, me, spirit) > RANGE_YARDS:
            return dict(result, status="out_of_range")
    if cooldown := play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                  include_spell_estimates=preview or action == "state"):
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview or action == "state":
        return dict(result, status="ready")

    origin = world.pos
    previous_arrival = play.teleport_arrival
    previous_spirit_teleport = spirit.last_teleport if spirit is not None else None
    previous_ids = {unit.guid for unit in spirits}
    deadline = time.monotonic() + timeout

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    if action == "place":
        def placed():
            return next((unit for unit in _owned(world, owner_field) if unit.guid not in previous_ids), None)

        play._wait(lambda: not same_session() or placed() is not None,
                   max(0.0, deadline - time.monotonic()))
        if not same_session():
            return dict(result, status="session_changed")
        new = placed()
        if new is None:
            return dict(result, status="placement_unconfirmed")
        return dict(result, status="placed", spirit=_describe(world, me, new))

    expected = result["spirit"]["position"]

    def arrival():
        new = play.teleport_arrival
        return new if new is not None and new is not previous_arrival else None

    def spirit_arrived():
        if play.objs.get(spirit.guid) is not spirit:
            return False
        pos = spirit.last_teleport
        return (pos is not None and pos is not previous_spirit_teleport
                and math.dist(pos, origin) <= LANDING_TOLERANCE)

    def confirmed():
        landing = arrival()
        return not same_session() or (landing is not None and spirit_arrived())

    play._wait(confirmed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    result.update(origin=origin, arrival=arrival())
    if result["arrival"] is None:
        return dict(result, status="arrival_unconfirmed")
    if (result["arrival"]["kind"] != "same_map" or result["arrival"]["map_id"] != map_id
            or math.dist(result["arrival"]["position"], expected) > LANDING_TOLERANCE):
        return dict(result, status="unexpected_destination")
    if not spirit_arrived():
        return dict(result, status="spirit_movement_unconfirmed")
    return dict(result, status="swapped", spirit_after=_describe(world, me, spirit),
                spirit_arrival=spirit.last_teleport)


def execute(world, args, positional, options, owner_field):
    if (positional not in ([], ["place"], ["transfer"])
            or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"
            or (not positional and options)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("transcendence timeout must be finite and positive")
    action = positional[0] if positional else "state"
    emit_data(world, "transcendence_result", _run(world, action, owner_field, "preview" in options, timeout))
