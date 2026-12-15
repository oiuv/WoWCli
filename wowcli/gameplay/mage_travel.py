"""Use learned city travel spells and confirm a mage portal's landing."""

import math
from time import monotonic

from wowcli.gameplay import location, transport_deck, world_view
from wowcli.gameplay.mage_destinations import PORTAL_ENTRIES, ROUTES
from wowcli.session import emit_data


MAGE = 8
SPELLCASTER_OBJECT = 22
INTERACTION_RANGE = 5.0
LANDING_RADIUS = 15.0
DEFAULT_TIMEOUT = 25.0
USAGE = ("usage: mage-travel | mage-travel teleport|portal DESTINATION_OR_SPELL_ID [preview=1] [timeout=SECONDS] "
         "| mage-travel use PORTAL_GUID [preview=1] [timeout=SECONDS]")


def _spell_id(route, action):
    return route.teleport if action == "teleport" else route.portal


def _spell_label(world, spell):
    return location.entry_name(world.client_catalog, "spell", spell)


def _key(name):
    return "-".join(name.casefold().replace("-", " ").split())


def _matches(world, query, action):
    key = _key(query)
    for route in ROUTES:
        spell = _spell_id(route, action)
        if key in (route.key, _key(route.name), str(spell)) or key == _key(_spell_label(world, spell) or ""):
            yield route


def _destination(route, action):
    return {"key": route.key, "name": route.name, **route.landing(action)._asdict()}


def _allowed_owner(world, guid):
    if guid == world.char_guid:
        return True
    group = world.party.group
    return bool(group and any(row["guid"] == str(guid) for row in group["members"]))


def _portal_object(obj):
    return (obj is not None and obj.kind == "go" and obj.go_type == SPELLCASTER_OBJECT
            and obj.entry in PORTAL_ENTRIES and obj.position() is not None)


def _portal_view(world, obj, owner_field):
    owner = obj.u64(owner_field)
    route = PORTAL_ENTRIES[obj.entry]
    return {"guid": str(obj.guid), "entry": obj.entry, "map_id": world.map_id, "position": obj.position(),
            "owner_guid": str(owner) if owner else None, "group_access": _allowed_owner(world, owner),
            "distance_yards": round(transport_deck.interaction_distance(world, obj), 2),
            "destination": _destination(route, "use"), "blocks": world_view.interaction_blocks(obj.go_flags)}


def _state(world, owner_field):
    play = world.play
    spells = []
    for route in ROUTES:
        for action in ("teleport", "portal"):
            spell = _spell_id(route, action)
            if spell in play.known_spells:
                spells.append({"action": action, "spell_id": spell, "spell_name": _spell_label(world, spell),
                               "destination": _destination(route, action)})
    portals = [_portal_view(world, obj, owner_field) for obj in play.objs.values() if _portal_object(obj)]
    return {"action": "state", "status": "observed", "spellbook_received": play.spellbook_seen,
            "learned": spells, "portals": sorted(portals, key=lambda row: (row["distance_yards"], row["guid"]))}


def _same_character(world, play, character):
    return world.play is play and world.char_guid == character


def _arrival(world, play, character, prior, destination, deadline):
    def landing():
        point = play.teleport_arrival
        if (point is not None and point is not prior and point["map_id"] == world.map_id
                and play.pending_worldport is None):
            return point
        return None

    play._wait(lambda: not _same_character(world, play, character) or landing() is not None,
               max(0.0, deadline - monotonic()))
    if not _same_character(world, play, character):
        return {"status": "session_changed"}
    point = landing()
    if point is None:
        return {"status": "arrival_unconfirmed"}
    matched = (point["map_id"] == destination.map_id
               and math.dist(point["position"], destination.position) <= LANDING_RADIUS)
    return {"status": "arrived" if matched else "unexpected_destination", "arrival": point}


def _cast(world, owner_field, action, query, preview, timeout):
    play, character = world.play, world.char_guid
    result = {"action": action, "preview": preview, "request_sent": False}
    if play.char_class != MAGE:
        return dict(result, status="not_mage")
    matching = list(_matches(world, query, action))
    known = [route for route in matching if _spell_id(route, action) in play.known_spells]
    if not known:
        return dict(result, status="spell_not_learned" if matching else "unknown_destination")
    if len(known) > 1:
        return dict(result, status="ambiguous_destination", spell_ids=[_spell_id(route, action) for route in known])

    route = known[0]
    spell = _spell_id(route, action)
    result.update(spell_id=spell, destination=_destination(route, action))
    if cooldown := play.combat.blocking_cooldown(character, spell_id=spell, catalog=world.client_catalog):
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    old_portals = set(play.objs)
    prior = play.teleport_arrival
    map_id = world.map_id
    deadline = monotonic() + timeout
    cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not _same_character(world, play, character):
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if action == "teleport":
        return dict(result, **_arrival(world, play, character, prior, route.landing(action), deadline))

    def created():
        if world.map_id != map_id or world.pos is None:
            return None
        return next((obj for obj in play.objects_of(route.entry, ("go",))
                     if obj.guid not in old_portals and _portal_object(obj)
                     and obj.u64(owner_field) == character), None)

    play._wait(lambda: not _same_character(world, play, character) or created() is not None,
               max(0.0, deadline - monotonic()))
    if not _same_character(world, play, character):
        return dict(result, status="session_changed")
    obj = created()
    return dict(result, status="portal_opened" if obj else "portal_unconfirmed",
                portal=_portal_view(world, obj, owner_field) if obj else None)


def _use(world, owner_field, token, preview, timeout):
    guid = int(token, 16 if token.lower().startswith("0x") else 10)
    if not 0 < guid < 1 << 64:
        raise ValueError("enter a positive 64-bit portal GUID")
    play, character = world.play, world.char_guid
    result = {"action": "use", "preview": preview, "request_sent": False, "portal_guid": str(guid)}
    obj = play.objs.get(guid)
    if not _portal_object(obj):
        return dict(result, status="portal_not_visible")
    portal = _portal_view(world, obj, owner_field)
    result["portal"] = portal
    if not portal["owner_guid"]:
        return dict(result, status="owner_unconfirmed")
    if not portal["group_access"]:
        return dict(result, status="outside_group")
    if portal["blocks"]:
        return dict(result, status="portal_blocked")
    if transport_deck.interaction_distance(world, obj) > INTERACTION_RANGE:
        return dict(result, status="out_of_range")
    if preview:
        return dict(result, status="ready")

    prior = play.teleport_arrival
    deadline = monotonic() + timeout
    world.gameobject_use(guid)
    result["request_sent"] = True
    return dict(result, **_arrival(world, play, character, prior, PORTAL_ENTRIES[obj.entry].landing("use"), deadline))


def execute(world, args, positional, options, owner_field):
    if (len(args) != len(positional) + len(options) or set(options) - {"preview", "timeout"}
            or options.get("preview", "1") != "1" or (not positional and options)
            or (positional and (len(positional) < 2 or positional[0] not in {"teleport", "portal", "use"}))
            or (positional[:1] == ["use"] and len(positional) != 2)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("mage-travel timeout must be finite and positive")
    action = positional[0] if positional else "state"
    play = world.play
    preview = "preview" in options
    if play.me() is None or world.pos is None or world.map_id is None or play.pending_worldport is not None:
        result = {"status": "unavailable", "action": action, "request_sent": False}
    elif action == "state":
        result = _state(world, owner_field)
    elif play.is_dead() or play.on_taxi() or play.own_spline is not None or world._mguid() != world.char_guid:
        result = {"status": "movement_unavailable", "action": action, "request_sent": False}
    elif action == "use":
        result = _use(world, owner_field, positional[1], preview, timeout)
    else:
        result = _cast(world, owner_field, action, " ".join(positional[1:]), preview, timeout)
    emit_data(world, "mage_travel_result", result)
