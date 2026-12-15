"""Read and change ordinary minimap tracking on the current character."""

import struct

from wowcli.gameplay import aura_cancel
from wowcli.session import emit_data


TRACK_HIDDEN = 0x02
USAGE = "usage: minimap-tracking [on|off SPELL_ID_OR_NAME]"


def flags(player, fields):
    creature_field, resource_field, player_bytes = fields
    return {"creature_mask": player.u32(creature_field), "resource_mask": player.u32(resource_field),
            "hidden": bool(player.u32(player_bytes) & TRACK_HIDDEN)}


def _marked(state, target):
    kind, index = target
    return state["hidden"] if kind == "hidden" else bool(state[kind + "_mask"] & (1 << (index - 1)))


def _available(world, metadata, state):
    play = world.play
    active = {aura["spell_id"] for _, aura in play.combat.auras.get(world.char_guid, {}).values()}
    complete = world.char_guid in play.combat.complete_auras
    rows = []
    for spell in sorted(metadata.keys() & (play.known_spells | active)):
        try:
            entry = world.client_catalog.lookup("spell", spell)
        except (OSError, ValueError, struct.error):
            entry = None
        targets = metadata[spell]
        rows.append({
            "spell_id": spell, "name": entry["name"] if entry else None,
            "known": spell in play.known_spells,
            "aura_active": True if spell in active else False if complete else None,
            "targets": [{"kind": kind, "index": index,
                         "tracked": _marked(state, (kind, index))} for kind, index in targets],
        })
    return rows


def _select(rows, query):
    if query.startswith('"') and query.endswith('"'):
        query = query[1:-1]
    if query.isascii() and query.isdecimal():
        matches = [row for row in rows if str(row["spell_id"]) == query.lstrip("0")]
    else:
        matches = [row for row in rows if row["name"] and row["name"].casefold() == query.casefold()]
    if len(matches) > 1:
        raise ValueError("tracking spell name is ambiguous. Use its spell ID from minimap-tracking.")
    return matches[0] if matches else None


def execute(world, writer, fields, args):
    if args and (len(args) < 2 or args[0] not in ("on", "off")):
        raise ValueError(USAGE)
    play, guid = world.play, world.char_guid
    player = play.me()
    event = "minimap_tracking_result" if args else "minimap_tracking"
    if player is None:
        emit_data(world, event, {"status": "unavailable"})
        return
    before = flags(player, fields)
    try:
        metadata = world.client_catalog.tracking_spell_effects
    except (OSError, ValueError, struct.error):
        emit_data(world, event, {"status": "data_unavailable", "masks": before})
        return

    rows = _available(world, metadata, before)
    if not args:
        emit_data(world, event, {"status": "ready", "masks": before, "spells": rows})
        return

    action, *parts = args
    query = " ".join(parts).strip()
    row = _select(rows, query)
    if row is None:
        emit_data(world, event, {"status": "unavailable_spell", "action": action, "query": query,
                                "request_sent": False, "masks": before})
        return
    spell = row["spell_id"]
    targets = metadata[spell]
    result = {"action": action, "spell_id": spell, "name": row["name"], "request_sent": False}

    def present():
        return world.play is play and world.char_guid == guid and play.me() is not None

    def matches():
        after = flags(play.me(), fields)
        marked = [_marked(after, target) for target in targets]
        return all(marked) if action == "on" else not any(marked)

    if matches():
        status = "unchanged"
    elif action == "on":
        if not row["known"]:
            status = "not_known"
        else:
            cast = world.casts.run(world, spell, None, 3.0, check_cooldown=True)
            result.update(request_sent=cast["status"] != "cooldown", cast_status=cast["status"])
            if cast["status"] in ("cooldown", "rejected"):
                status = cast["status"]
                if cast.get("reason_name"):
                    result["reason"] = cast["reason_name"]
            else:
                play._wait(lambda: not present() or matches(), 3.0)
                status = "enabled" if present() and matches() else "unconfirmed"
    else:
        def send(spell_id):
            world.send_packet(aura_cancel.CANCEL_AURA, aura_cancel.encode_request(writer, guid, spell_id))

        removal = aura_cancel.cancel(world, guid, str(spell), send, present)
        result["request_sent"] = removal["request_sent"]
        if removal["status"] == "removed":
            play._wait(lambda: not present() or matches(), 3.0)
            status = "disabled" if present() and matches() else "unconfirmed"
        else:
            status = removal["status"]

    state = flags(play.me(), fields) if present() else None
    emit_data(world, event, dict(result, status=status, masks=state))
