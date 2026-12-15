"""Create or refill a Healthstone and share a warlock's Soulwell."""

import math
from time import monotonic

from wowcli.gameplay import inventory, transport_deck, world_view
from wowcli.session import emit_data


CREATE = 6201
SOULWELL = 29893
WELL_ENTRY = 181621
ITEM = 5512
# The Healthstone's heal (6262) uses the second item spell slot in build 18414.
HEAL_CHARGE_SLOT = 1
MAX_CHARGES = 3
SPELLCASTER_OBJECT = 22
INTERACTION_RANGE = 5.0
DEFAULT_TIMEOUT = 15.0
USAGE = ("usage: healthstone | healthstone create|place-well [preview=1] [timeout=SECONDS] | "
         "healthstone take WELL_GUID [preview=1] [timeout=SECONDS]")


def _stone(play, charge_field):
    for bag, slot, guid, entry, _ in play.inventory():
        if entry == ITEM:
            obj = play.objs.get(guid)
            charges = inventory.item_charges(obj, charge_field)[HEAL_CHARGE_SLOT] if obj is not None else None
            return {"item_id": ITEM, "guid": str(guid), "bag": bag, "slot": slot, "charges": charges}
    return None


def _is_well(obj):
    return (obj is not None and obj.kind == "go" and obj.entry == WELL_ENTRY
            and obj.go_type == SPELLCASTER_OBJECT and obj.position() is not None)


def _wells(play):
    return (obj for obj in play.objects_of(WELL_ENTRY, ("go",)) if _is_well(obj))


def _view(world, obj, owner_field):
    owner = obj.u64(owner_field)
    group = world.party.group
    access = (owner == world.char_guid or bool(group and any(row["guid"] == str(owner) for row in group["members"])))
    return {"guid": str(obj.guid), "entry": WELL_ENTRY, "owner_guid": str(owner) if owner else None,
            "group_access": access if owner else None, "position": obj.position(),
            "distance_yards": round(transport_deck.interaction_distance(world, obj), 2),
            "blocks": world_view.interaction_blocks(obj.go_flags)}


def _guid(token):
    guid = int(token, 16 if token.lower().startswith("0x") else 10)
    if not 0 < guid < 1 << 64:
        raise ValueError("enter a positive 64-bit Soulwell GUID")
    return guid


def _receipt(before, current):
    if current is None:
        return None
    if before is None:
        return "created"
    if (current["guid"] == before["guid"] and before["charges"] is not None
            and current["charges"] is not None and current["charges"] > before["charges"]):
        return "refilled"
    return None


def _perform(world, owner_field, charge_field, action, guid, preview, timeout):
    play, character = world.play, world.char_guid
    before = _stone(play, charge_field)
    result = {"action": action, "preview": preview, "request_sent": False, "healthstone": before}
    if action == "take":
        result["well_guid"] = str(guid)
        obj = play.objs.get(guid)
        if not _is_well(obj):
            return dict(result, status="well_not_visible")
        well = _view(world, obj, owner_field)
        result["well"] = well
        if well["group_access"] is None:
            return dict(result, status="owner_unconfirmed")
        if not well["group_access"]:
            return dict(result, status="outside_group")
        if well["blocks"]:
            return dict(result, status="well_blocked")
        if transport_deck.interaction_distance(world, obj) > INTERACTION_RANGE:
            return dict(result, status="out_of_range")
    else:
        spell = CREATE if action == "create" else SOULWELL
        result["spell_id"] = spell
        if spell not in play.known_spells:
            return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
        if cooldown := play.combat.blocking_cooldown(character, spell_id=spell, catalog=world.client_catalog):
            return dict(result, status="cooldown", cooldown=cooldown)

    if action != "place-well" and before is not None and before["charges"] == MAX_CHARGES:
        return dict(result, status="already_full")
    if preview:
        return dict(result, status="ready")

    previous_wells = {obj.guid for obj in _wells(play)} if action == "place-well" else set()
    map_id = world.map_id
    deadline = monotonic() + timeout

    def same_session():
        return world.play is play and world.char_guid == character and world.map_id == map_id

    if action == "take":
        world.gameobject_use(guid)
        result["request_sent"] = True
    else:
        cast = world.casts.run(world, spell, None, timeout, check_cooldown=True)
        result.update(cast=cast, request_sent=cast["status"] != "cooldown")
        if not same_session():
            return dict(result, status="session_changed")
        if cast["status"] != "executed":
            return dict(result, status=cast["status"])

    def observed():
        if action == "place-well":
            return next((obj for obj in _wells(play)
                         if obj.guid not in previous_wells and obj.u64(owner_field) == character), None)
        return _receipt(before, _stone(play, charge_field))

    play._wait(lambda: not same_session() or observed() is not None, max(0.0, deadline - monotonic()))
    if not same_session():
        return dict(result, status="session_changed")
    receipt = observed()
    if action == "place-well":
        return dict(result, status="well_placed" if receipt else "well_unconfirmed",
                    well=_view(world, receipt, owner_field) if receipt else None)
    return dict(result, status=receipt or "item_unconfirmed", healthstone=_stone(play, charge_field))


def execute(world, args, positional, options, owner_field, charge_field):
    if (len(args) != len(positional) + len(options) or set(options) - {"preview", "timeout"}
            or options.get("preview", "1") != "1"
            or not (not args or positional in (["create"], ["place-well"])
                    or len(positional) == 2 and positional[0] == "take")):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("healthstone timeout must be finite and positive")

    action = positional[0] if positional else "state"
    guid = _guid(positional[1]) if action == "take" else None
    play = world.play
    if play.me() is None or world.pos is None or world.map_id is None or play.pending_worldport is not None:
        result = {"action": action, "status": "unavailable", "request_sent": False}
    elif action == "state":
        wells = [_view(world, obj, owner_field) for obj in _wells(play)]
        result = {"action": action, "status": "observed", "request_sent": False,
                  "healthstone": _stone(play, charge_field), "spellbook_received": play.spellbook_seen,
                  "create_learned": CREATE in play.known_spells, "place_well_learned": SOULWELL in play.known_spells,
                  "wells": sorted(wells, key=lambda well: (well["distance_yards"], well["guid"]))}
    elif play.is_dead() or play.on_taxi() or world._mguid() != world.char_guid:
        result = {"action": action, "status": "unavailable", "request_sent": False}
    else:
        result = _perform(world, owner_field, charge_field, action, guid, "preview" in options, timeout)
    emit_data(world, "healthstone_result", result)
