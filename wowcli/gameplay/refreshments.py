"""Find carried food and drink and confirm their recovery auras."""

import math
import struct

from wowcli.gameplay import item_use
from wowcli.session import emit_data


COMMANDS = {"refreshments", "eat", "drink"}
RESOURCES = {"food": "health", "drink": "mana"}


def carried(world, level):
    inventory = world.play.inventory()
    try:
        records = world.client_catalog.refreshments({entry for _, _, _, entry, _ in inventory})
    except (OSError, ValueError, struct.error) as exc:
        raise ValueError(f"food and drink lookup requires the extracted 18414 item and spell tables: {exc}") from exc
    rows = {}
    for bag, slot, guid, entry, count in inventory:
        if entry not in records:
            continue
        record = records[entry]
        item = rows.setdefault(entry, dict(record, entry=entry, count=0, slots=[],
                                          meets_level=level >= record["required_level"]))
        item["count"] += count
        item["slots"].append({"bag": bag, "slot": slot, "guid": str(guid), "count": count})
    return [rows[entry] for entry in sorted(rows)]


def matching_auras(current, before, recovery_spells):
    return [{"slot": slot, "spell_id": aura["spell_id"], "resource": resource}
            for slot, (updated, aura) in sorted(current.items())
            if before.get(slot) != (updated, aura)
            for resource, spells in recovery_spells.items()
            if aura["spell_id"] in spells]


def consume(world, item, resource, timeout):
    source = item["slots"][0]
    aura_state = world.play.combat.auras
    before = dict(aura_state.get(world.char_guid, {}))
    recovery_spells = item["recovery_spells"]

    def observed():
        return matching_auras(aura_state.get(world.char_guid, {}), before, recovery_spells)

    used = item_use.confirm(world, source["bag"], source["slot"], int(source["guid"]),
                            item["entry"], timeout=timeout)
    if used["status"] in {"executed", "consumed"}:
        world.play._wait(lambda: {aura["resource"] for aura in observed()} == recovery_spells.keys(), 2.0)
    auras = observed()
    started = used["status"] in {"executed", "consumed"} and any(aura["resource"] == resource for aura in auras)
    return {"status": "recovery_started" if started else used["status"],
            "requested_resource": resource, "item_use": used, "recovery_auras": auras}


def execute(world, level_field, verb, args, options):
    if verb == "refreshments" and (options or len(args) > 1 or (args and args[0] not in RESOURCES)):
        raise ValueError("usage: refreshments [food|drink]")
    if options.keys() - {"timeout"}:
        raise ValueError(f"usage: {verb} [ITEM_ID_OR_NAME] [timeout=SECONDS]")
    timeout = float(options.get("timeout", 15))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("item use timeout must be finite and positive")
    player = world.play.me()
    if player is None:
        raise ValueError("player state has not arrived yet")
    items = carried(world, player.u32(level_field))
    if verb == "refreshments":
        if args:
            items = [row for row in items if RESOURCES[args[0]] in row["recovery_spells"]]
        emit_data(world, "refreshments", {"items": items})
        return

    resource = "health" if verb == "eat" else "mana"
    query = " ".join(args).strip('"').casefold()
    matches = [row for row in items if resource in row["recovery_spells"]]
    if query:
        matches = [row for row in matches if query in (str(row["entry"]), row["name"].casefold())]
    else:
        usable = [row for row in matches if row["meets_level"]]
        matches = usable or matches

    if len(matches) == 1 and matches[0]["meets_level"]:
        result = consume(world, matches[0], resource, timeout)
    else:
        status = "selection_required" if len(matches) > 1 else "level_required" if matches else "not_carried"
        result = {"status": status, "requested_resource": resource, "choices": matches}
    emit_data(world, "refreshment_result", result)
