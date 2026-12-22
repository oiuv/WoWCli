"""Read-only preparation report for a party or raid's intended instance."""

import struct

from wowcli.gameplay import consumables, playerbots, repair
from wowcli.session import emit_data


COMMAND = "instance-preflight"
USAGE = "usage: instance-preflight MAP_ID [finder=DUNGEON_ID]"
ROLE_NAMES = ("tank", "healer", "dps")


def _ids(args):
    if (not 1 <= len(args) <= 2 or not args[0].isdecimal()
            or (len(args) == 2 and not (args[1].startswith("finder=") and args[1][7:].isdecimal()))):
        raise ValueError(USAGE)
    map_id = int(args[0])
    finder_id = int(args[1][7:]) if len(args) == 2 else None
    if not 0 < map_id <= 0xFFFFFFFF or finder_id is not None and not 0 < finder_id <= 0xFFFFFFFF:
        raise ValueError(USAGE)
    return map_id, finder_id


def _lookup(catalog, kind, entry):
    try:
        return catalog.lookup(kind, entry) or {}
    except (OSError, ValueError, struct.error):
        return {}


def _has_encounter_credits(catalog, map_id):
    try:
        credits = catalog.encounter_credit_index
        if credits is None:
            return False
        return any(
            (catalog.lookup("dungeon-encounter", encounter_id) or {}).get("map_id") == map_id
            for mapping in (credits.kills, credits.spells)
            for rows in mapping.values()
            for encounter_id, _, _ in rows
        )
    except (OSError, ValueError, struct.error):
        return False


def _gear(world, inventory_field, durability_fields):
    rows = [row for row in repair.read_items(world, inventory_field, durability_fields) if row["slot_name"]]
    damaged = [dict(row, remaining_percent=round(100 * row["durability"] / row["max_durability"], 1))
               for row in rows if row["durability"] < row["max_durability"]]
    damaged.sort(key=lambda row: (row["remaining_percent"], row["slot"]))
    return {"observed_pieces": len(rows), "damaged": damaged,
            "broken_slots": [row["slot_name"] for row in damaged if row["durability"] == 0]}


def report(world, writer, fields, args):
    map_id, finder_id = _ids(args)
    if world.play.me() is None:
        raise ValueError("wait for the character")
    inventory_field, durability_fields, skills_field, charge_field = fields
    info = _lookup(world.client_catalog, "map", map_id)
    if info and info.get("instance_type") not in {1, 2}:
        raise ValueError("choose a dungeon or raid map ID")
    if finder_id is not None:
        finder_map = _lookup(world.client_catalog, "lfg-dungeon", finder_id).get("map_id")
        if finder_map != map_id:
            raise ValueError("finder ID must identify this dungeon or raid map")

    saved = world.instance_lockouts.query(world, map_id)
    supplies = consumables.list_items(world, writer, skills_field, charge_field)
    finder = world.lfg_eligibility.preview_join(world, finder_id) if finder_id is not None else None
    bots = playerbots.roster_report(world) if world.party.group is not None else {"status": "not_grouped", "bots": []}
    party = world.party.snapshot()
    group = party["group"]
    rows = group["members"] if group else []
    roles = {role: [row["name"] for row in rows if row["online"] and role in row["role_names"]]
             for role in ROLE_NAMES}
    lockout = dict(saved, scope="self")
    try:
        has_portals = bool(world.client_catalog.travel_portals)
    except (OSError, ValueError, struct.error):
        has_portals = False
    local_data = {"travel_portals": has_portals,
                  "encounter_credits": _has_encounter_credits(world.client_catalog, map_id)}
    return {"map_id": map_id, "name": info.get("name"), "group": group, "assigned_roles": roles,
            "unassigned_members": [row["name"] for row in rows if row["online"]
                                   and not set(row["role_names"]).intersection(ROLE_NAMES)],
            "offline_members": [row["name"] for row in rows if not row["online"]],
            "ready_check": party["ready_check"], "playerbots": bots, "personal_lockouts": lockout,
            "finder": finder, "local_data": local_data, "durability": _gear(world, inventory_field, durability_fields),
            "consumables": supplies}


def execute(world, writer, fields, args):
    emit_data(world, "instance_preflight", report(world, writer, fields, args))
