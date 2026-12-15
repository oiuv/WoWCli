"""Place a warlock's Demonic Circle and confirm the realm's teleport."""

import math
from time import monotonic

from wowcli.gameplay import transport_deck
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


WARLOCK = 9
CIRCLE_ENTRY = 191083
PLACE_SPELLS = (48018, 104135)
TELEPORT_SPELLS = (48020, 104136)
IN_RANGE_AURA = 62388
RANGE_YARDS = 40.0
DEFAULT_TIMEOUT = 15.0
USAGE = "usage: demonic-circle [place|teleport] [preview=1] [timeout=SECONDS]"


def _circles(world, owner_field):
    return [obj for obj in world.play.objects_of(CIRCLE_ENTRY, ("go",))
            if obj.u64(owner_field) == world.char_guid and obj.position() is not None]


def _view(world, obj):
    return {"guid": str(obj.guid), "map_id": world.map_id, "position": obj.position(),
            "distance_yards": round(transport_deck.interaction_distance(world, obj), 2)}


def _range_aura(world):
    snapshot = world.play.combat.snapshot(world.char_guid)
    if any(row["spell_id"] == IN_RANGE_AURA and row["remaining_ms"] != 0
           for row in snapshot["auras"]):
        return True
    return False if snapshot["aura_baseline_received"] else None


def _teleport_status(world, obj):
    if obj is None:
        return "no_visible_circle", None
    aura = _range_aura(world)
    if transport_deck.interaction_distance(world, obj) > RANGE_YARDS:
        return "out_of_range", aura
    return ("ready" if aura else "waiting_for_range_aura"), aura


def _move(world, action, owner_field, preview, timeout):
    play, character = world.play, world.char_guid
    result = {"action": action, "preview": preview, "request_sent": False}
    if play.me() is None or world.pos is None or world.map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    if play.char_class != WARLOCK:
        return dict(result, status="not_warlock")
    if play.is_dead():
        return dict(result, status="dead")
    if play.on_taxi() or world._mguid() != character:
        return dict(result, status="movement_unavailable")

    circles = _circles(world, owner_field)
    circle = circles[0] if len(circles) == 1 else None
    result["circle"] = _view(world, circle) if circle else None
    result["range_yards"] = RANGE_YARDS
    choices = PLACE_SPELLS if action == "place" else TELEPORT_SPELLS
    spell = next((spell for spell in choices if spell in play.known_spells), None)
    if spell is None:
        return dict(result, status="spell_not_learned")
    active = spell_override(world, spell)
    active_spell = active["spell_id"] if active else spell
    result["spell_id"] = active_spell

    def same_character():
        return world.play is play and world.char_guid == character

    deadline = monotonic() + timeout
    if action != "place":
        if len(circles) > 1:
            return dict(result, status="circle_unconfirmed")
        status, aura = _teleport_status(world, circle)
        if action == "teleport" and not preview and status == "waiting_for_range_aura":
            play._wait(lambda: not same_character()
                       or play.objs.get(circle.guid) is not circle
                       or _teleport_status(world, circle)[0] != "waiting_for_range_aura", min(timeout, 2.0))
            if not same_character():
                return dict(result, status="session_changed")
            if play.objs.get(circle.guid) is not circle:
                return dict(result, status="circle_changed")
            status, aura = _teleport_status(world, circle)
        result["realm_range_aura"] = aura
        if status != "ready":
            return dict(result, status=status)

    cooldown = play.combat.blocking_cooldown(character, spell_id=active_spell, catalog=world.client_catalog)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if action == "state" or preview:
        return dict(result, status="ready")

    previous_ids = {obj.guid for obj in circles}
    previous_arrival = play.teleport_arrival
    origin = {"map_id": world.map_id, "position": world.pos}
    remaining = deadline - monotonic()
    if remaining <= 0:
        return dict(result, status="timed_out")
    cast = world.casts.run(world, spell, None, remaining, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_character():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    remaining = max(0.0, deadline - monotonic())
    if action == "place":
        def placed():
            return next((obj for obj in _circles(world, owner_field) if obj.guid not in previous_ids), None)

        play._wait(lambda: not same_character() or placed() is not None, remaining)
        if not same_character():
            return dict(result, status="session_changed")
        current = placed()
        return dict(result, status="placed" if current else "placement_unconfirmed",
                    circle=_view(world, current) if current else result["circle"])

    def landing():
        current = play.teleport_arrival
        if (current is not None and current is not previous_arrival and play.pending_worldport is None
                and current["map_id"] == world.map_id):
            return current
        return None

    play._wait(lambda: not same_character() or landing() is not None, remaining)
    if not same_character():
        return dict(result, status="session_changed")
    arrival = landing()
    if arrival is None:
        return dict(result, status="arrival_unconfirmed", **{"from": origin})

    expected = result["circle"]
    arrived = (arrival["kind"] == "same_map" and arrival["map_id"] == expected["map_id"]
               and math.dist(arrival["position"], circle.position() or expected["position"]) <= 3.0)
    return dict(result, status="arrived" if arrived else "unexpected_destination",
                arrival=arrival, **{"from": origin})


def execute(world, args, positional, options, owner_field):
    if (positional not in ([], ["place"], ["teleport"])
            or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"
            or (not positional and options)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("demonic-circle timeout must be finite and positive")
    action = positional[0] if positional else "state"
    result = _move(world, action, owner_field, "preview" in options, timeout)
    emit_data(world, "demonic_circle_result", result)
