"""Estimate consumable reagents and reusable items for an ordinary player cast."""

import struct
from collections import Counter

from wowcli.gameplay import inventory


def requirements(world, spell, *, count=1, materials=None):
    """Tool categories are descriptive. Spell::CheckItems checks the specific totem item IDs."""
    # The craft command deliberately requires consumables to be in bags.
    crafting = materials is not None
    errors = []
    if materials is None:
        try:
            materials = world.client_catalog.spell_materials(spell)
        except (OSError, ValueError, struct.error):
            materials = []
            errors.append("materials")
    try:
        tools, categories = world.client_catalog.spell_tools(spell)
    except (OSError, ValueError, struct.error):
        tools, categories = [], []
        errors.append("tools")

    result = {"materials": [], "tools": [], "tool_categories": categories}
    if errors:
        result["unavailable"] = errors
    if not materials and not tools:
        return dict(result, status="unavailable" if errors else "none")

    bags = inventory.carried_counts(world.play)
    worn = Counter()
    for _, _, _, entry, amount in world.play.equipped_inventory():
        worn[entry] += amount
    incomplete = world.play.me() is None or 0 in bags or 0 in worn

    def describe(entry, needed, *, tool=False):
        available = bags[entry] + (worn[entry] if tool or not crafting else 0)
        missing = max(0, needed - available)
        return {"item_id": entry, "name": inventory.describe_item(world, 0, entry, bags[entry])["name"],
                "in_bags": bags[entry], "equipped": worn[entry], "total_needed": needed,
                "missing_count": None if missing and incomplete else missing}

    for row in materials:
        item = describe(row["item_id"], row["required_count"] * count)
        if not crafting and item["equipped"] and item["total_needed"] > item["in_bags"]:
            item["may_consume_equipped"] = True
        result["materials"].append(dict(row, **item))
    result["tools"] = [describe(entry, 1, tool=True) for entry in tools]
    missing = [item["missing_count"] for item in result["materials"] + result["tools"]]
    if any(missing):
        return dict(result, status="unmet")
    if None in missing:
        return dict(result, status="unknown")
    return dict(result, status="unavailable" if errors else "met")
