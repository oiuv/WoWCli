"""Conjure mage food and verify servings taken from a Refreshment Table."""

import math
from time import monotonic

from wowcli.gameplay import transport_deck, world_view
from wowcli.session import emit_data


CONJURE = 42955
PLACE_TABLE = 43987
# Minimum caster level and the item from the corresponding triggered spell.
PERSONAL_FOOD = ((90, 80610), (85, 65499), (80, 43523), (74, 43518),
                 (64, 65517), (54, 65516), (44, 65515), (33, 65500))
# Table interaction spells can create a different item from personal conjuring.
TABLE_FOOD = {211363: 80618, 207387: 65499, 207386: 43523, 186812: 34062}
SPELLCASTER_OBJECT = 22
INTERACTION_RANGE = 5.0
DEFAULT_TIMEOUT = 15.0
COMMANDS = {"conjure-refreshment", "refreshment-table"}
CONJURE_USAGE = "usage: conjure-refreshment [preview=1] [timeout=SECONDS]"
TABLE_USAGE = ("usage: refreshment-table | refreshment-table place [preview=1] [timeout=SECONDS] | "
               "refreshment-table take TABLE_GUID [preview=1] [timeout=SECONDS]")


def _table(obj):
    return (obj is not None and obj.kind == "go" and obj.go_type == SPELLCASTER_OBJECT
            and obj.entry in TABLE_FOOD and obj.position() is not None)


def _tables(play):
    return (obj for entry in TABLE_FOOD for obj in play.objects_of(entry, ("go",)) if _table(obj))


def _view(world, obj, owner_field):
    owner = obj.u64(owner_field)
    group = world.party.group
    access = (owner == world.char_guid or bool(group and any(row["guid"] == str(owner) for row in group["members"])))
    return {"guid": str(obj.guid), "entry": obj.entry, "item_id": TABLE_FOOD[obj.entry],
            "owner_guid": str(owner) if owner else None, "group_access": access if owner else None,
            "position": obj.position(), "distance_yards": round(transport_deck.interaction_distance(world, obj), 2),
            "blocks": world_view.interaction_blocks(obj.go_flags)}


def _read_guid(token):
    guid = int(token, 16 if token.lower().startswith("0x") else 10)
    if not 0 < guid < 1 << 64:
        raise ValueError("enter a positive 64-bit table GUID")
    return guid


def _take_target(world, guid, owner_field, result):
    obj = world.play.objs.get(guid)
    if not _table(obj):
        return "table_not_visible"
    table = _view(world, obj, owner_field)
    result.update(table=table, item_id=table["item_id"])
    if table["group_access"] is None:
        return "owner_unconfirmed"
    if not table["group_access"]:
        return "outside_group"
    if table["blocks"]:
        return "table_blocked"
    if transport_deck.interaction_distance(world, obj) > INTERACTION_RANGE:
        return "out_of_range"
    return "ready"


def _perform(world, action, level, owner_field, guid, preview, timeout):
    play, character, map_id = world.play, world.char_guid, world.map_id
    result = {"action": action, "status": "ready", "preview": preview, "request_sent": False}
    if action == "take":
        result["table_guid"] = str(guid)
        result["status"] = _take_target(world, guid, owner_field, result)
    else:
        spell = CONJURE if action == "conjure" else PLACE_TABLE
        result["spell_id"] = spell
        if spell not in play.known_spells:
            return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
        if cooldown := play.combat.blocking_cooldown(character, spell_id=spell, catalog=world.client_catalog):
            return dict(result, status="cooldown", cooldown=cooldown)
        if action == "conjure":
            item = next((entry for minimum, entry in PERSONAL_FOOD if level >= minimum), None)
            if item is None:
                return dict(result, status="level_required")
            result["item_id"] = item

    if result["status"] != "ready" or preview:
        return result

    def same_session():
        return world.play is play and world.char_guid == character and world.map_id == map_id

    item = result.get("item_id")
    before = play.item_count(item) if item is not None else None
    previous = {obj.guid for obj in _tables(play)} if action == "place" else set()
    deadline = monotonic() + timeout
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

    if action == "place":
        def placed():
            return next((obj for obj in _tables(play)
                         if obj.guid not in previous and obj.u64(owner_field) == character), None)

        play._wait(lambda: not same_session() or placed() is not None, max(0.0, deadline - monotonic()))
        if not same_session():
            return dict(result, status="session_changed")
        obj = placed()
        return dict(result, status="table_placed" if obj else "table_unconfirmed",
                    table=_view(world, obj, owner_field) if obj else None)

    play._wait(lambda: not same_session() or play.item_count(item) > before, max(0.0, deadline - monotonic()))
    if not same_session():
        return dict(result, status="session_changed")
    count = play.item_count(item)
    return dict(result, status="received" if count > before else "item_unconfirmed",
                count_before=before, count_after=count, received=max(0, count - before))


def execute(world, verb, args, positional, options, level_field, owner_field):
    if verb == "conjure-refreshment":
        valid, action, usage = not positional, "conjure", CONJURE_USAGE
    else:
        valid = (not args or positional == ["place"] or len(positional) == 2 and positional[0] == "take")
        action, usage = positional[0] if positional else "state", TABLE_USAGE
    if (not valid or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(usage)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("refreshment timeout must be finite and positive")

    guid = _read_guid(positional[1]) if action == "take" else None
    play = world.play
    player = play.me()
    if player is None or world.pos is None or world.map_id is None or play.pending_worldport is not None:
        result = {"action": action, "status": "unavailable", "request_sent": False}
    elif action == "state":
        rows = [_view(world, obj, owner_field) for obj in _tables(play)]
        result = {"action": action, "status": "observed", "request_sent": False,
                  "spellbook_received": play.spellbook_seen, "place_learned": PLACE_TABLE in play.known_spells,
                  "tables": sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))}
    elif play.is_dead() or play.on_taxi() or world._mguid() != world.char_guid:
        result = {"action": action, "status": "unavailable", "request_sent": False}
    else:
        result = _perform(world, action, player.u32(level_field), owner_field, guid, "preview" in options, timeout)
    event = "conjure_refreshment_result" if verb == "conjure-refreshment" else "refreshment_table_result"
    emit_data(world, event, result)
