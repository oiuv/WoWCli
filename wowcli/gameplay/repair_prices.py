"""Estimate repair charges from build 18414 data without opening a vendor or spending money."""

import math
import struct

from wowcli.gameplay import reputation


def _float32(number):
    return struct.unpack("<f", struct.pack("<f", number))[0]


def _discount(world, vendor, faction_field):
    if vendor is None:
        return None, None, 0
    try:
        faction = world.client_catalog.vendor_faction(vendor.u32(faction_field))
    except (OSError, ValueError, struct.error):
        return None, None, None
    if faction == 0:
        return faction, None, 0
    standing = world.reputation.for_faction(world, faction) if faction else None
    rank = standing["rank"] if standing else None
    if rank not in reputation.RANK_NAMES:
        return faction, None, None
    return faction, rank, max(0, reputation.RANK_NAMES.index(rank) - 3) * 5


def _factors(world, entry):
    catalog = world.client_catalog
    # Prefer realm records already received. Listing damage never fetches templates.
    template = world.item_templates.records.get(entry)
    appearance = world.item_templates.appearances.get(entry)
    if template:
        level, quality = template.item_level, template.quality
    else:
        local = catalog.lookup("item", entry)
        if not local:
            return None
        level, quality = local["item_level"], local["quality"]
    if appearance:
        item_class, subclass = appearance.item_class, appearance.subclass
    else:
        base = catalog.equipment_type(entry)
        if not base:
            return None
        item_class, subclass = base[:2]
    return catalog.repair_factors(level, quality, item_class, subclass)


def _cost(world, row, discount):
    if discount is None:
        return None
    try:
        factors = _factors(world, row["entry"])
    except (OSError, ValueError, struct.error):
        return None
    if factors is None:
        return None
    multiplier, quality = factors
    if not math.isfinite(quality) or quality < 0:
        return None
    # Player::DurabilityRepair truncates twice per item. Realm-specific rate is unknown.
    lost = row["max_durability"] - row["durability"]
    initial = int(lost * multiplier * quality)
    return max(1, int(_float32(initial * _float32(1 - discount / 100))))


def quote(world, items, money, vendor, faction_field):
    faction, rank, discount = _discount(world, vendor, faction_field)
    priced = [dict(row, estimated_copper=_cost(world, row, discount)) for row in items]
    costs = [row["estimated_copper"] for row in priced]
    total = sum(costs) if None not in costs else None
    return {"items": priced, "money_copper": money, "vendor": vendor.entry if vendor else None,
            "vendor_guid": str(vendor.guid) if vendor else None, "faction_id": faction,
            "reputation_rank": rank, "discount_percent": discount, "estimated_copper": total,
            "estimated_affordable": money >= total if total is not None else None,
            "price_basis": "standard_rate" if vendor else "base_price"}
