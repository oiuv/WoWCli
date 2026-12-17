"""Character-specific local appearance plans for the realm's transmog service."""

import json
import sqlite3

from wowcli import local_profiles
from wowcli.gameplay import transmog
from wowcli.session import emit_data


COMMAND = "transmog-profile"
USAGE = ("usage: transmog-profile list | show NAME | save NAME SLOT=SOURCE [...] [replace=1] "
         "| apply NAME NPC_ENTRY [confirm=1] | delete NAME")
APPLICATION_ID = 0x57435450


def _open(path):
    return local_profiles.open_file(path, APPLICATION_ID, "transmog_profiles")


def _character(world, cli):
    return json.dumps((cli.host.casefold(), cli.auth_port, cli.world_port, cli.realm,
                       str(world.char_guid)), separators=(",", ":"))


def _slot_inputs(world, inventory_field, tokens):
    _, slots, confirmed = transmog._set_arguments(["1", *tokens])
    if confirmed:
        raise ValueError(USAGE)
    vault = world.void_storage.items or ()
    result = {}
    for slot, selector in slots.items():
        if selector == "original":
            result[slot] = selector
        else:
            item = transmog.item_source(world, inventory_field, selector, vault)
            result[slot] = f"void:{item.guid}" if item.location == "void" else str(item.guid)
    return result


def _access(db, character, action, name, slots=None, replace=False):
    return local_profiles.access(db, "transmog_profiles", character, action, name, slots, replace)


def execute(world, writer, encode_guid, fields, cli, args):
    if not args or args[0] not in {"list", "show", "save", "apply", "delete"}:
        raise ValueError(USAGE)
    action, *params = args
    name = params[0] if params else None
    if action == "list":
        if params:
            raise ValueError(USAGE)
    elif not name or len(name) > 48 or any(ord(char) < 32 or char == "=" for char in name):
        raise ValueError(USAGE)
    if action in {"show", "delete"} and len(params) != 1:
        raise ValueError(USAGE)
    if action == "apply" and (len(params) not in {2, 3} or params[2:] not in ([], ["confirm=1"])):
        raise ValueError(USAGE)
    path = getattr(cli, "transmog_profiles", None)
    if not path:
        raise ValueError("start play with --transmog-profiles FILE")
    if world.play.me() is None:
        raise ValueError("wait for the character")
    slots, replace = None, False
    if action == "save":
        selects = params[1:]
        replace = selects[-1:] == ["replace=1"]
        slots = _slot_inputs(world, fields[0], selects[:-1] if replace else selects)
    try:
        db = _open(path)
        try:
            result = _access(db, _character(world, cli), action, name, slots, replace)
        finally:
            db.close()
    except (OSError, sqlite3.Error) as exc:
        raise ValueError(f"cannot access transmog profiles: {exc}") from None
    if action == "apply" and result["status"] == "ok":
        plan = [f"{slot}={selector}" for slot, selector in result["slots"].items()]
        transmog.execute_set(world, writer, encode_guid, fields, [params[1], *plan, *params[2:]],
                             profile_name=result["name"])
        return
    emit_data(world, "transmog_profile", result)
