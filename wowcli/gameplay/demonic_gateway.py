"""Pair a warlock's Demonic Gateway endpoints and confirm a player's arrival."""

import math
from time import monotonic
from typing import NamedTuple

from wowcli.gameplay import casting, transport_deck
from wowcli.session import emit_data


SPELL = 111771
WARLOCK = 9
PURPLE, GREEN = 59271, 59262
COLORS = {PURPLE: "purple", GREEN: "green"}
SUMMON_SPELLS = {PURPLE: 113890, GREEN: 113886}
CHARGES = {PURPLE: (113915, 113916, 113917, 113918, 113919),
           GREEN: (113903, 113911, 113912, 113913, 113914)}
COOLDOWN_AURA = 113942
SPELLCLICK = 0x01000000
PLACEMENT_RANGE = (20.0, 70.0)
CLICK_RANGE = 3.5
LANDING_RANGE = 4.0
DEFAULT_TIMEOUT = 20.0
USAGE = "usage: demonic-gateway | demonic-gateway place X,Y,Z [preview=1] [timeout=SECONDS] | demonic-gateway use GUID [to=GUID] [preview=1] [timeout=SECONDS]"


class Fields(NamedTuple):
    summoner: int
    creator: int
    npc_flags: int


def _owner(world, obj, fields):
    if owner := obj.u64(fields.summoner) or obj.u64(fields.creator):
        return owner
    owner, spell = world.combat_log.summons.get(obj.guid, (0, 0))
    return owner if spell == SUMMON_SPELLS[obj.entry] else 0


def _endpoints(world):
    return [obj for entry in COLORS for obj in world.play.objects_of(entry, ("unit",))
            if obj.alive() and obj.position() is not None]


def _pair(world, obj, fields):
    owner = _owner(world, obj, fields)
    other = [peer for peer in _endpoints(world)
             if owner and peer.entry != obj.entry and _owner(world, peer, fields) == owner]
    return other[0] if len(other) == 1 else None


def _charges(world, obj):
    state = world.play.combat.snapshot(obj.guid)
    effects = {row["spell_id"] for row in state["auras"] if row["remaining_ms"] != 0}
    visible = [count for count, spell in enumerate(CHARGES[obj.entry], 1) if spell in effects]
    return max(visible, default=0) if visible or state["aura_baseline_received"] else None


def _cooldown(world):
    state = world.play.combat.snapshot(world.char_guid)
    return next((aura for aura in state["auras"]
                 if aura["spell_id"] == COOLDOWN_AURA and aura["remaining_ms"] != 0), None)


def _group_owner(world, owner):
    if owner == world.char_guid:
        return True
    group = world.party.group
    return bool(group and any(row["guid"] == str(owner) for row in group["members"]))


def _view(world, obj, fields):
    owner = _owner(world, obj, fields)
    return {"guid": str(obj.guid), "color": COLORS[obj.entry], "owner_guid": str(owner) if owner else None,
            "position": obj.position(), "distance_yards": round(transport_deck.interaction_distance(world, obj), 2),
            "charges": _charges(world, obj), "group_access": _group_owner(world, owner) if owner else None}


def _same_character(world, play, character):
    return world.play is play and world.char_guid == character


def _place(world, fields, destination, preview, timeout):
    play, character = world.play, world.char_guid
    result = {"action": "place", "preview": preview, "request_sent": False, "spell_id": SPELL,
              "map_id": world.map_id, "origin": world.pos, "destination": destination}
    if play.char_class != WARLOCK or SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned")
    distance = math.dist(world.pos, destination)
    if not PLACEMENT_RANGE[0] <= distance <= PLACEMENT_RANGE[1]:
        return dict(result, status="placement_out_of_range", distance_yards=round(distance, 2))
    if cooldown := play.combat.blocking_cooldown(character, spell_id=SPELL, catalog=world.client_catalog):
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    previous = {obj.guid for obj in _endpoints(world)}
    deadline = monotonic() + timeout
    cast = world.casts.run(world, SPELL, None, timeout, destination=destination, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not _same_character(world, play, character):
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def placed():
        new = {obj.entry: obj for obj in _endpoints(world)
               if obj.guid not in previous and _owner(world, obj, fields) == character}
        if (len(new) == 2 and world.map_id == result["map_id"]
                and math.dist(new[PURPLE].position(), result["origin"]) <= LANDING_RANGE
                and math.dist(new[GREEN].position(), destination) <= LANDING_RANGE):
            return [_view(world, new[entry], fields) for entry in COLORS]
        return None

    play._wait(lambda: not _same_character(world, play, character) or placed() is not None,
               max(0.0, deadline - monotonic()))
    if not _same_character(world, play, character):
        return dict(result, status="session_changed")
    pair = placed()
    return dict(result, status="placed" if pair else "placement_unconfirmed", endpoints=pair)


def _use(world, fields, guid, preview, timeout, destination_guid=None):
    play, character = world.play, world.char_guid
    result = {"action": "use", "preview": preview, "request_sent": False, "source_guid": str(guid)}
    source = play.objs.get(guid)
    if (source is None or source.kind != "unit" or source.entry not in COLORS
            or not source.alive() or source.position() is None):
        return dict(result, status="endpoint_not_visible")
    owner = _owner(world, source, fields)
    result["source"] = _view(world, source, fields)
    if owner and not _group_owner(world, owner):
        return dict(result, status="outside_group")
    partner = _pair(world, source, fields)
    observed = partner is not None
    if destination_guid is not None:
        expected = play.objs.get(destination_guid)
        if (expected is None or expected not in _endpoints(world) or expected.entry == source.entry
                or (partner is not None and partner is not expected)):
            return dict(result, status="endpoint_mismatch")
        other_owner = _owner(world, expected, fields)
        if owner and other_owner and owner != other_owner:
            return dict(result, status="endpoint_mismatch")
        partner = expected
    elif not owner:
        return dict(result, status="owner_unconfirmed")
    if partner is None:
        return dict(result, status="pair_unconfirmed")
    distance = math.dist(source.position(), partner.position())
    if not PLACEMENT_RANGE[0] - LANDING_RANGE <= distance <= PLACEMENT_RANGE[1] + LANDING_RANGE:
        return dict(result, status="pair_unconfirmed")
    result["destination"] = _view(world, partner, fields)
    result["pair_source"] = "observed" if observed else "requested"

    def condition():
        if not _same_character(world, play, character):
            return "session_changed"
        if (play.objs.get(guid) is not source or play.objs.get(partner.guid) is not partner
                or not source.alive() or not partner.alive() or source.position() is None
                or partner.position() is None):
            return "gateway_changed"
        current_owner = _owner(world, source, fields)
        if current_owner and not _group_owner(world, current_owner):
            return "outside_group"
        if world.pos is None or play.pending_worldport is not None or play.is_dead():
            return "unavailable"
        if not source.u32(fields.npc_flags) & SPELLCLICK:
            return "not_clickable"
        if transport_deck.interaction_distance(world, source) > CLICK_RANGE:
            return "out_of_range"
        if _cooldown(world):
            return "cooldown"
        return "ready" if _charges(world, source) else "waiting_for_charge"

    deadline = monotonic() + timeout
    status = condition()
    if status == "waiting_for_charge" and not preview:
        play._wait(lambda: condition() != "waiting_for_charge", timeout)
        status = condition()
    if status == "cooldown":
        result["cooldown"] = _cooldown(world)
    if status != "ready" or preview:
        return dict(result, status=status)

    remaining = deadline - monotonic()
    if remaining <= 0:
        return dict(result, status="timed_out")
    result["source"] = _view(world, source, fields)
    result["destination"] = _view(world, partner, fields)
    expected = result["destination"]["position"]
    map_id, correction = world.map_id, play.pos_corrected
    world.spellclick(guid)

    def arrived():
        return (world.map_id == map_id and world.pos is not None and play.pending_worldport is None
                and play.pos_corrected > correction and play.own_spline is None
                and math.dist(world.pos, expected) <= LANDING_RANGE and _cooldown(world) is not None)

    play._wait(lambda: not _same_character(world, play, character) or arrived(), remaining)
    result["request_sent"] = True
    if not _same_character(world, play, character):
        return dict(result, status="session_changed")
    result["cooldown"] = _cooldown(world)
    if not arrived():
        return dict(result, status="arrival_unconfirmed")
    return dict(result, status="arrived", arrival={"map_id": world.map_id, "position": world.pos})


def _guid(token):
    guid = int(token, 16 if token.lower().startswith("0x") else 10)
    if not 0 < guid < 1 << 64:
        raise ValueError("enter a positive 64-bit endpoint GUID")
    return guid


def execute(world, args, positional, options, fields):
    flags = {"preview", "timeout", "to"} if positional[:1] == ["use"] else {"preview", "timeout"}
    if (len(args) != len(positional) + len(options)
            or not (not positional and not options or len(positional) == 2 and positional[0] in {"place", "use"})
            or set(options) - flags or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("demonic-gateway timeout must be finite and positive")
    play = world.play
    action = positional[0] if positional else "state"
    preview = "preview" in options
    if play.me() is None or world.pos is None or world.map_id is None or play.pending_worldport is not None:
        result = {"status": "unavailable", "action": action, "request_sent": False}
    elif action == "state":
        endpoints = [_view(world, obj, fields) for obj in _endpoints(world)]
        result = {"status": "observed", "action": action, "map_id": world.map_id,
                  "endpoints": sorted(endpoints, key=lambda row: (row["distance_yards"], row["guid"])),
                  "cooldown": _cooldown(world)}
    elif (play.is_dead() or play.on_taxi() or play.own_spline is not None
          or world._mguid() != world.char_guid):
        result = {"status": "movement_unavailable", "action": action, "request_sent": False}
    elif action == "place":
        result = _place(world, fields, casting.ground_destination(positional[1]), preview, timeout)
    else:
        destination = _guid(options["to"]) if "to" in options else None
        result = _use(world, fields, _guid(positional[1]), preview, timeout, destination)
    emit_data(world, "demonic_gateway_result", result)
