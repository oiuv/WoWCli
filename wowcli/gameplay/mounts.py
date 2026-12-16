"""Read the mount collection and verify riding state on the 18414 realm."""

import struct
import time

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


COMMANDS = {"mounts", "mount-state", "mount", "dismount", "mount-special"}
CANCEL_MOUNT_AURA = 0x10E3
SPECIAL_REQUEST, SPECIAL_BROADCAST = 0x0082, 0x003A
UNIT_FLAG_MOUNT = 0x08000000


def state(world, flags_field, display_field):
    player = world.play.me()
    return {
        "mounted": bool(player.u32(flags_field) & UNIT_FLAG_MOUNT) if player is not None else None,
        "display_id": player.u32(display_field) if player is not None else None,
        "on_taxi": world.play.on_taxi(),
    }


def receive_special(world, reader, display_field):
    rider = PacketGuid()
    rider.masks(reader, (5, 7, 0, 3, 2, 1, 4, 6))
    rider.seqs(reader, (7, 2, 0, 4, 5, 6, 1, 3))
    guid = rider.value()
    if not guid or reader.remaining():
        raise ValueError("invalid mount special animation")
    unit = world.play.objs.get(guid)
    display_id = (unit.u32(display_field) or None) if unit is not None else None
    emit_data(world, "mount_special", {"rider_guid": str(guid), "mount_display_id": display_id})


def flight_blocker(world):
    me = world.play.me()
    if not me or not (me.unit_flags & UNIT_FLAG_MOUNT):
        return "not_mounted"
    flight = world.play.flight
    if not flight.authorized or not flight.speed or flight.speed < 7:
        return "flight_unavailable"
    return None


def collection(world):
    try:
        spells = world.client_catalog.known_mount_spells(world.play.known_spells)
    except (OSError, ValueError, struct.error) as exc:
        return {"spellbook_received": world.play.spellbook_seen, "catalog_error": str(exc), "mounts": []}
    return {"spellbook_received": world.play.spellbook_seen, "catalog_error": None, "mounts": spells}


def active_spell(world):
    mounted_spells = {row["spell_id"] for row in collection(world)["mounts"]}
    auras = world.play.combat.auras.get(world.char_guid, {})
    active = {aura["spell_id"] for _, aura in auras.values()} & mounted_spells
    return active.pop() if len(active) == 1 else None


def _spell_id(world, query):
    if query.isdecimal():
        spell = int(query)
        if 1 <= spell <= 0xFFFFFFFF:
            return spell
        raise ValueError("mount spell ID is out of range")
    catalog = collection(world)
    if catalog["catalog_error"]:
        raise ValueError("mount names require the extracted client data. Use the spell ID instead.")
    matches = [mount for mount in catalog["mounts"] if query.casefold() == (mount["name"] or "").casefold()]
    if not matches:
        matches = [mount for mount in catalog["mounts"] if query.casefold() in (mount["name"] or "").casefold()]
    if len(matches) == 1:
        return matches[0]["spell_id"]
    if matches:
        raise ValueError("more than one known mount matches. Use its exact name or spell ID.")
    raise ValueError("no known mount matches. Use mounts to list your collection.")


def execute(world, verb, args, flags_field, display_field):
    query = " ".join(args)
    if len(query) > 1 and query[0] == query[-1] == '"':
        query = query[1:-1].strip()
    if verb == "mounts":
        result = collection(world)
        if query:
            selected = query.casefold()
            result["mounts"] = [
                row for row in result["mounts"]
                if selected == str(row["spell_id"]) or selected in (row["name"] or "").casefold()
            ]
        emit_data(world, "mounts", result)
        return
    if verb in ("mount-state", "dismount", "mount-special") and args:
        raise ValueError(f"{verb} does not take arguments")

    def observe():
        return state(world, flags_field, display_field)

    current = observe()
    if verb == "mount-state":
        emit_data(world, "mount_state", current)
        return
    if current["mounted"] is None:
        raise ValueError("player state has not arrived yet")
    if verb == "mount-special":
        if current["on_taxi"]:
            status = "on_taxi"
        elif not current["mounted"]:
            status = "not_mounted"
        else:
            # The realm broadcasts to nearby observers and sends no echo to the rider.
            world.send_packet(SPECIAL_REQUEST, b"")
            status = "sent"
        emit_data(world, "mount_special_result", dict(current, status=status, sent=status == "sent"))
        return
    if verb == "dismount":
        if current["on_taxi"]:
            status = "on_taxi"
        elif not current["mounted"]:
            status = "already_dismounted"
        else:
            world.send_packet(CANCEL_MOUNT_AURA, b"")
            world.play._wait(lambda: observe()["mounted"] is False, 5.0)
            current = observe()
            status = "dismounted" if current["mounted"] is False else "unconfirmed"
        emit_data(world, "dismount_result", dict(current, status=status))
        return

    if not query:
        raise ValueError("usage: mount SPELL_ID_OR_NAME")
    spell = _spell_id(world, query)
    emit_data(world, "mount_result", summon(world, spell, observe, 10.0))


def summon(world, spell, observe, timeout):
    current = observe()
    result = {"spell_id": spell}
    if current["on_taxi"]:
        status = "on_taxi"
    elif current["mounted"]:
        status = "already_mounted"
    elif world.play.spellbook_seen and spell not in world.play.known_spells:
        status = "not_known"
    elif current["mounted"] is None:
        status = "character_unavailable"
    elif timeout <= 0:
        status = "timed_out"
    else:
        deadline = time.monotonic() + timeout
        # Allow two seconds for the mounted flag after the cast result when the budget permits.
        cast_timeout = min(timeout, max(8.0, timeout - 2.0))
        cast = world.casts.run(world, spell, None, cast_timeout)
        remaining = max(0.0, deadline - time.monotonic())
        if cast["status"] != "rejected" and not observe()["mounted"] and remaining:
            world.play._wait(lambda: observe()["mounted"] is True, min(2.0, remaining))
        current = observe()
        if cast["status"] == "rejected":
            status = "rejected"
            result["reason"] = cast["reason"]
        else:
            status = "mounted" if current["mounted"] else "unconfirmed"
    return dict(current, **result, status=status)
