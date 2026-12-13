"""Link realm item-set membership to optional build 18414 bonus definitions."""

import struct
from collections import Counter

from wowcli.gameplay import inventory, location, professions
from wowcli.session import emit_data


def definition(catalog, set_id):
    if not set_id:
        return None
    try:
        row = catalog.lookup("item-set", set_id)
    except (OSError, ValueError, struct.error):
        return {"id": set_id, "status": "data_unavailable"}
    if not row:
        return {"id": set_id, "status": "not_found"}
    bonuses = [dict(bonus, name=location.entry_name(catalog, "spell", bonus["spell_id"]))
               for bonus in row["bonuses"]]
    return dict(row, status="known", bonuses=bonuses,
                required_skill_name=location.entry_name(catalog, "skill", row["required_skill_id"]))


def equipped(world, writer, inventory_field):
    """Keep each equipped instance, including broken pieces that count on this realm."""
    play = world.play
    if play.me() is None:
        raise ValueError("wait for the character")
    slots = inventory.equipment_slots(play, inventory_field)
    items = {}
    for slot, guid in slots.items():
        obj = play.objs.get(guid)
        if not obj or not obj.entry:
            raise ValueError(f"waiting for equipped item in {inventory.SLOT_NAMES[slot]}")
        items[slot] = guid, obj.entry
    world.item_templates.fetch(world, writer, items.values())
    if slots != inventory.equipment_slots(play, inventory_field):
        raise ValueError("equipment changed while loading set details, retry set-bonuses")
    return items


def _pieces(world, items):
    pieces = {}
    for slot, (guid, entry) in items.items():
        template = world.item_templates.records[entry]
        if template.item_set_id:
            pieces.setdefault(template.item_set_id, []).append(
                {"slot": inventory.SLOT_NAMES[slot], "guid": str(guid), "entry": entry, "name": template.name})
    return pieces


def _requirements(world, set_id, skills_field):
    result = definition(world.client_catalog, set_id)
    if result["status"] != "known":
        return result
    skill_id = result["required_skill_id"]
    rank = None
    if skill_id:
        ranks = professions.skill_ranks(world.play.me(), skills_field, effective=True)
        rank = next((row["rank"] for row in ranks if row["skill_id"] == skill_id), 0)
    skill_met = not skill_id or rank >= result["required_skill_rank"]
    result.update(skill_rank=rank, skill_met=skill_met)
    return result


def changes(world, before, after, skills_field):
    """Compare maps of slot to entry, using the realm membership of each piece."""
    records = world.item_templates.records

    def counts(items):
        return Counter(records[entry].item_set_id for entry in items.values())

    old, new = counts(before), counts(after)
    rows = []
    for key in sorted(old.keys() | new.keys()):
        if not key or old[key] == new[key]:
            continue
        info = _requirements(world, key, skills_field)
        change = {"id": key, "name": info.get("name"), "status": info["status"],
                  "before": old[key], "after": new[key], "skill_met": info.get("skill_met"),
                  "gained_spell_ids": None, "lost_spell_ids": None}
        if info["status"] == "known":
            def eligible(count):
                return {b["spell_id"] for b in info["bonuses"] if info["skill_met"] and b["pieces"] <= count}

            previous, projected = eligible(old[key]), eligible(new[key])
            change.update(gained_spell_ids=sorted(projected - previous), lost_spell_ids=sorted(previous - projected))
        rows.append(change)
    return rows


def compare_item(world, writer, inventory_field, skills_field, worn, rows, entry, instance_guid):
    """Predict one slot at a time. Swapping two already worn items preserves the counts."""
    records = world.item_templates.records
    changed = []
    for row in rows:
        row["set_changes"] = []
        old = row["equipped"]
        old_id = records[old["entry"]].item_set_id if old else 0
        if old_id != records[entry].item_set_id:
            changed.append(row)
    if not changed or instance_guid in worn.values():
        return
    try:
        items = equipped(world, writer, inventory_field)
    except ValueError:
        # An unrelated slot can still be loading. Keep the ordinary item comparison.
        for row in changed:
            row["set_changes"] = None
        return
    if {slot: guid for slot, (guid, _) in items.items()} != worn:
        raise ValueError("equipment changed during comparison, retry item-info")
    current = {slot: item for slot, (_, item) in items.items()}
    for row in changed:
        projected = {**current, row["slot"]: entry}
        row["set_changes"] = changes(world, current, projected, skills_field)


def _progress(world, set_id, pieces, skills_field, observed):
    result = _requirements(world, set_id, skills_field)
    result.update(equipped=pieces, equipped_count=len(pieces))
    if result["status"] != "known":
        return result
    for bonus in result["bonuses"]:
        missing = max(0, bonus["pieces"] - len(pieces))
        bonus.update(missing_pieces=missing, eligible=not missing and result["skill_met"],
                     spell_known=bonus["spell_id"] in world.play.known_spells,
                     aura_observed=bonus["spell_id"] in observed)
    return result


def execute(world, writer, inventory_field, skills_field, args):
    if len(args) > 1 or (args and not 0 < int(args[0]) < 1 << 32):
        raise ValueError("usage: set-bonuses [SET_ID]")
    pieces = _pieces(world, equipped(world, writer, inventory_field))
    wanted = [int(args[0])] if args else sorted(pieces)
    state = world.play.combat.snapshot(world.char_guid)
    observed = {row["spell_id"] for row in state["auras"]}
    rows = [_progress(world, key, pieces.get(key, []), skills_field, observed) for key in wanted]
    emit_data(world, "set_bonuses", {"sets": rows})
