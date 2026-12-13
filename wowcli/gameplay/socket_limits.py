"""Project the realm's per-item and equipped limits for socketed gems."""

from wowcli.gameplay import inventory, item_limits


def fetch_missing(world, templates, writer, entries):
    missing = [(0, e) for e in sorted(entries) if e and e not in templates.records]
    if missing:
        try:
            templates.fetch(world, writer, missing)
        except ValueError:
            # Unavailable rows make a negative result inconclusive.
            pass


def evaluate(catalog, records, added, proposed, other, *, worn, equipping=False):
    """Entries of zero indicate occupied sockets whose contents are still unknown."""
    checks = []
    rules = {}
    unresolved = False
    for entry in added:
        if entry not in records:
            unresolved = True
            continue
        gem = records[entry]
        if gem.flags & item_limits.UNIQUE_EQUIPPED:
            rules["unique", entry] = 1
        category = gem.limit_category_id
        if category:
            rules["category", category] = item_limits.definition(catalog, category).get("maximum")

    known = list(proposed.values())
    if worn:
        known.extend(entry for entries in other.values() for entry in entries)
    for (kind, key), maximum in rules.items():
        def matches(entry):
            if not entry:
                return False
            if kind == "unique":
                return entry == key
            return entry in records and records[entry].limit_category_id == key

        on_item = [number for number, entry in proposed.items() if matches(entry)]
        elsewhere = [inventory.GEAR_NAMES[slot] for slot, entries in other.items()
                     for entry in entries if matches(entry)] if worn else []
        uncertain = maximum is None or any(not value or (kind == "category" and value not in records)
                                           for value in known)
        reason = None
        if maximum is not None and len(on_item) > maximum:
            reason = 89 if equipping and kind == "category" else 76
        elif maximum is not None and len(on_item) + len(elsewhere) > maximum:
            reason = 67 if kind == "unique" else 75
        status = "blocked" if reason else "unknown" if uncertain else "clear"
        checks.append({"rule": kind, "id": key, "maximum": maximum, "sockets": on_item,
                       "other_slots": elsewhere, "status": status, "reason_code": reason})
    status = next((value for value in ("blocked", "unknown") if any(c["status"] == value for c in checks)), "clear")
    if unresolved and status == "clear":
        status = "unknown"
    return {"status": status, "scope": "equipped" if worn else "item", "checks": checks}


def preview(world, templates, writer, inventory_field, guid, rows, read_gems):
    """Check the projected target plus all other slots if the target is worn."""
    slots = inventory.equipment_slots(world.play, inventory_field)
    worn = guid in slots.values()
    added = [r["gem_entry"] for r in rows if r["consume_guid"]]
    records = templates.records
    proposed = {r["socket"]: r["gem_entry"] or 0 for r in rows if r["action"] != "empty"}
    other = {}
    if any(records[e].limit_category_id or records[e].flags & item_limits.UNIQUE_EQUIPPED for e in added):
        if worn:
            for slot, item_guid in slots.items():
                if item_guid == guid or slot >= len(inventory.GEAR_NAMES):
                    continue
                item = world.play.objs.get(item_guid)
                other[slot] = [item.entry, *read_gems(item)] if item else [0]
        # Read retained gems and other items by entry, never as a carried gem GUID.
        entries = {e for values in other.values() for e in values} | set(proposed.values())
        fetch_missing(world, templates, writer, entries)
        if slots != inventory.equipment_slots(world.play, inventory_field):
            raise ValueError("equipment changed, repeat the socket preview")
    return evaluate(world.client_catalog, records, added, proposed, other, worn=worn)
