"""Read the mount collection and verify riding state on the 18414 realm."""

import struct

from wowcli.session import emit_data


COMMANDS = {"mounts", "mount-state", "mount", "dismount"}
CANCEL_MOUNT_AURA = 0x10E3
UNIT_FLAG_MOUNT = 0x08000000


def state(world, flags_field, display_field):
    player = world.play.me()
    return {
        "mounted": bool(player.u32(flags_field) & UNIT_FLAG_MOUNT) if player is not None else None,
        "display_id": player.u32(display_field) if player is not None else None,
        "on_taxi": world.play.on_taxi(),
    }


def collection(world):
    try:
        spells = world.client_catalog.known_mount_spells(world.play.known_spells)
    except (OSError, ValueError, struct.error) as exc:
        return {"spellbook_received": world.play.spellbook_seen, "catalog_error": str(exc), "mounts": []}
    return {"spellbook_received": world.play.spellbook_seen, "catalog_error": None, "mounts": spells}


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
    if verb in ("mount-state", "dismount") and args:
        raise ValueError(f"{verb} does not take arguments")

    def observe():
        return state(world, flags_field, display_field)

    current = observe()
    if verb == "mount-state":
        emit_data(world, "mount_state", current)
        return
    if current["mounted"] is None:
        raise ValueError("player state has not arrived yet")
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
    result = {"spell_id": spell}
    if current["on_taxi"]:
        status = "on_taxi"
    elif current["mounted"]:
        status = "already_mounted"
    elif world.play.spellbook_seen and spell not in world.play.known_spells:
        status = "not_known"
    else:
        cast = world.casts.run(world, spell, None, 8.0)
        if cast["status"] != "rejected" and not observe()["mounted"]:
            world.play._wait(lambda: observe()["mounted"] is True, 2.0)
        current = observe()
        if cast["status"] == "rejected":
            status = "rejected"
            result["reason"] = cast["reason"]
        else:
            status = "mounted" if current["mounted"] else "unconfirmed"
    emit_data(world, "mount_result", dict(current, **result, status=status))
