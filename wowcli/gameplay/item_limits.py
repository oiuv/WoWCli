"""Shared item limits from realm templates and the 18414 ItemLimitCategory table."""

import struct

from wowcli.gameplay import inventory


UNIQUE_EQUIPPED = 0x00080000


def definition(catalog, category_id):
    if not category_id:
        return None
    try:
        row = catalog.lookup("item-limit", category_id)
    except (OSError, ValueError, struct.error):
        return {"id": category_id, "status": "data_unavailable"}
    return dict(row, status="known") if row else {"id": category_id, "status": "not_found"}


def conflict(limit, records, current, target):
    """Count equipped items other than the one this move would replace."""
    if not limit:
        return None
    slots = [inventory.GEAR_NAMES[slot] for slot, entry in current.items()
             if slot != target and slot < len(inventory.GEAR_NAMES)
             and records[entry].limit_category_id == limit["id"]]
    if not slots:
        return None
    if limit["status"] != "known":
        reason = "limit_data_unavailable"
    elif len(slots) >= limit["maximum"]:
        # Player::CanEquipUniqueItem also applies possession limits on equip.
        reason = "item_limit_category"
    else:
        return None
    return {"reason": reason, "limit_category": limit, "conflicting_slots": slots}
