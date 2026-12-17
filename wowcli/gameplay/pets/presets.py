"""Save and restore named slot assignments and ability choices."""

from contextlib import closing
from hashlib import sha256
import json
import sqlite3

from wowcli import local_profiles
from wowcli.gameplay.pets import collection, journal
from wowcli.session import emit_data


COMMAND = "pet-preset"
APPLICATION_ID = 0x57435054
TABLE = "pet_presets"
USAGE = ("usage: pet-preset list | show NAME | save NAME [replace=1] "
         "| apply NAME [confirm=1] | delete NAME")


def _scope(cli):
    parts = (cli.host.casefold(), cli.auth_port, cli.world_port, cli.realm, cli.account.upper())
    return sha256(json.dumps(parts).encode("utf-8")).hexdigest()


def _selected(world, pet):
    return {choice["slot"]: choice["ability_id"] for choice in collection.abilities(world, pet) if choice["selected"]}


def _snapshot(world, reader):
    pets, slots = journal.read(world, reader)
    owned = {row["pet_id"]: row for row in pets}
    result = {}
    for row in slots:
        pet = owned.get(row["pet_id"])
        if not row["unlocked"] or not row["pet_id"]:
            continue
        if pet is None:
            raise ValueError("an equipped pet is missing from the journal, refresh it and retry")
        result[str(row["slot"])] = {"pet_id": str(pet["pet_id"]), "species": pet["species"], "nickname": pet["nickname"],
                                    "abilities": {str(key): value for key, value in _selected(world, pet).items()}}
    if not result:
        raise ValueError("equip a battle pet before saving a preset")
    return result


def _check(world, pets, slots, planned):
    unlocked = {row["slot"]: row["pet_id"] for row in slots if row["unlocked"]}
    owned = {row["pet_id"]: row for row in pets}
    result = []
    for key, expected in sorted(planned.items(), key=lambda pair: int(pair[0])):
        slot, pet_id = int(key), int(expected["pet_id"])
        pet = owned.get(pet_id)
        row = dict(expected, slot=slot, current_pet_id=str(unlocked[slot]) if slot in unlocked else None,
                   health=pet["health"] if pet else None, status="available")
        result.append(row)
        if slot not in unlocked:
            row["status"] = "slot_locked"
        elif pet is None or pet["species"] != expected["species"]:
            row["status"] = "pet_unavailable"
        else:
            flags = world.client_catalog.battle_pet_species_flags.get(pet["species"], 0)
            available = {(str(choice["slot"]), choice["ability_id"]) for choice in collection.abilities(world, pet)
                         if choice["unlocked"]}
            if flags & 0x80:
                row["status"] = "companion_only"
            elif not expected["abilities"].items() <= available:
                row["status"] = "ability_unavailable"
    return result


def _apply(world, reader, pack, writer, profile, confirmed):
    if confirmed:
        journal.require_editable(world)
    pets, slots = journal.read(world, reader)
    plan = _check(world, pets, slots, profile["slots"])
    result = {"name": profile["name"], "slots": plan, "preview": not confirmed}
    if any(row["status"] != "available" for row in plan):
        return dict(result, status="blocked")
    if not confirmed:
        return dict(result, status="preview")

    owned = {row["pet_id"]: row for row in pets}
    for row in plan:
        row.update(status="not_attempted", changes=[])
    for row in plan:
        pet_id = int(row["pet_id"])
        pet = owned[pet_id]
        try:
            row["changes"].append(journal._equip(world, reader, pack, row["slot"], pet_id))
            for ability in row["abilities"].values():
                journal.require_editable(world)
                receipt = collection._edit(world, reader, pack, writer, pet, "pet-ability", str(ability))
                row["changes"].append(receipt)
                if receipt["status"] == "unconfirmed":
                    raise ValueError("ability change was not confirmed")
        except (ValueError, SystemExit) as exc:
            row.update(status="stopped", reason=str(exc))
            return dict(result, status="stopped")
        row["status"] = "confirmed"

    current_pets, current_slots = journal.read(world, reader)
    equipped = {slot["slot"]: slot["pet_id"] for slot in current_slots if slot["unlocked"]}
    owned = {pet["pet_id"]: pet for pet in current_pets}
    for row in plan:
        pet_id = int(row["pet_id"])
        current = owned.get(pet_id)
        selection = _selected(world, current) if current is not None else {}
        if equipped.get(row["slot"]) != pet_id or any(selection.get(int(slot)) != ability
                                                       for slot, ability in row["abilities"].items()):
            row["status"] = "unconfirmed"
    return dict(result, status="confirmed" if all(row["status"] == "confirmed" for row in plan) else "unconfirmed")


def execute(world, reader, pack, writer, cli, args):
    if not args or args[0] not in {"list", "show", "save", "apply", "delete"}:
        raise ValueError(USAGE)
    action, *params = args
    name = params[0] if params else None
    options = params[1:]
    if action == "list":
        if params:
            raise ValueError(USAGE)
    elif (not name or len(name) > 48 or not name.isprintable() or "=" in name
          or options and not (action == "save" and options == ["replace=1"]
                              or action == "apply" and options == ["confirm=1"])):
        raise ValueError(USAGE)
    path = getattr(cli, "pet_presets", None)
    if not path:
        raise ValueError("start play with --pet-presets FILE")
    slots = _snapshot(world, reader) if action == "save" else None
    try:
        with closing(local_profiles.open_file(path, APPLICATION_ID, TABLE)) as db:
            result = local_profiles.access(db, TABLE, _scope(cli), action, name, slots, bool(options))
    except (OSError, sqlite3.Error) as exc:
        raise ValueError(f"could not access pet presets: {exc}") from None
    if action == "apply" and result["status"] == "ok":
        result = _apply(world, reader, pack, writer, result, bool(options))
    emit_data(world, "pet_preset", result)
