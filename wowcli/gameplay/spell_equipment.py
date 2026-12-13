"""Compare 18414 combat spell requirements with the player's equipped items."""

import struct

from wowcli.gameplay import inventory


WEAPON, ARMOR = 2, 4
MAIN, OFF, RANGED = 15, 16, 17
WEAPONS = {
    0: "one_hand_axe", 1: "two_hand_axe", 2: "bow", 3: "gun", 4: "one_hand_mace",
    5: "two_hand_mace", 6: "polearm", 7: "one_hand_sword", 8: "two_hand_sword", 9: "obsolete",
    10: "staff", 11: "one_hand_exotic", 12: "two_hand_exotic", 13: "fist", 14: "miscellaneous",
    15: "dagger", 16: "thrown", 17: "spear", 18: "crossbow", 19: "wand", 20: "fishing_pole",
}


def _inventory_match(mask, kind, slot):
    # Item::IsFitToSpellRequirements accepts flexible one-hand weapons in either hand.
    if not mask or (kind == 13 and mask & ((1 << 21) | (1 << 22))):
        return True
    if mask == 1 << 22:
        return slot == OFF
    return kind < 32 and bool(mask & (1 << kind))


def _check(play, catalog, rule, slot, guid, durability_fields):
    info = {"slot": inventory.GEAR_NAMES[slot], "guid": str(guid) if guid else None}
    if not guid:
        return dict(info, status="empty")
    obj = play.objs.get(guid)
    if not obj or not obj.entry:
        return dict(info, status="unknown")
    info["entry"] = obj.entry
    try:
        item = catalog.equipment_type(obj.entry)
    except (OSError, ValueError, struct.error):
        item = None
    if item is None:
        return dict(info, status="unknown")
    item_class, subclass, kind = item
    info.update(item_class=item_class, subclass=subclass, inventory_type=kind)
    if item_class != rule.item_class:
        return dict(info, status="wrong_class")
    if rule.subclass_mask and (subclass >= 32 or not rule.subclass_mask & (1 << subclass)):
        return dict(info, status="wrong_subclass")
    if not _inventory_match(rule.inventory_mask, kind, slot):
        return dict(info, status="wrong_inventory_type")
    # Spell::CheckItems explicitly checks durability for hand-specific requirements.
    current, maximum = durability_fields
    if (rule.main_hand or rule.off_hand) and obj.u32(maximum) and not obj.u32(current):
        return dict(info, status="broken")
    return dict(info, status="matched")


def report(world, spell, inventory_field, durability_fields):
    catalog = world.client_catalog
    if not hasattr(catalog, "spell_equipment"):
        return {"status": "unknown"}
    try:
        rule = catalog.spell_equipment(spell)
    except (OSError, ValueError, struct.error):
        return {"status": "unknown"}
    if not rule:
        return {"status": "not_required"}
    hands = [i for i, required in ((MAIN, rule.main_hand), (OFF, rule.off_hand)) if required]
    result = {"item_class": rule.item_class, "subclass_mask": rule.subclass_mask,
              "inventory_type_mask": rule.inventory_mask,
              "required_hands": [inventory.GEAR_NAMES[i] for i in hands]}
    if rule.target_item:
        return dict(result, status="item_target")
    if rule.item_class == WEAPON:
        slots = hands or (MAIN, OFF, RANGED)
        result["allowed_types"] = [WEAPONS.get(i, str(i)) for i in range(32) if rule.subclass_mask & (1 << i)]
    elif rule.item_class == ARMOR and rule.subclass_mask == 1 << 6 and not hands:
        slots = (OFF,)
        result["allowed_types"] = ["shield"]
    else:
        return dict(result, status="not_checked")
    if world.play.me() is None:
        return dict(result, status="unknown")
    equipped = inventory.equipment_slots(world.play, inventory_field)
    items = [_check(world.play, catalog, rule, slot, equipped.get(slot), durability_fields) for slot in slots]
    states = {item["status"] for item in items}
    if hands:
        # Every required hand must match. One definite mismatch is enough to rule it out.
        ok = states == {"matched"}
        uncertain = states <= {"unknown", "matched"}
    else:
        ok = "matched" in states
        uncertain = "unknown" in states
    status = "matched" if ok else "unknown" if uncertain else "mismatch"
    return dict(result, status=status, items=items)
