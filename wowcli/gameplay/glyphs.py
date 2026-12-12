"""Learned glyphs and the active talent group's sockets on build 18414."""

from wowcli.gameplay import item_use, talent_changes, talents
from wowcli.session import emit_data


COMMANDS = {"glyphs", "glyph-learn", "glyph-apply", "glyph-clear"}
KINDS = {0: "major", 1: "minor"}


def _choice(catalog, spell):
    glyph, aura, kind = catalog.glyph_applications[spell]
    name = (catalog.lookup("spell", spell) or {}).get("name")
    return {"glyph_id": glyph, "spell_id": spell, "name": name,
            "aura_spell_id": aura, "type": KINDS.get(kind)}


def _items(world, level):
    catalog, play = world.client_catalog, world.play
    for bag, slot, guid, entry, count in play.inventory():
        record = catalog.glyph_item(entry)
        if not record:
            continue
        choice = _choice(catalog, record["spell_id"])
        if choice["spell_id"] in play.known_spells:
            status = "already_known"
        elif not record["class_mask"] & (1 << (play.char_class - 1)):
            status = "wrong_class"
        elif level < record["required_level"]:
            status = "level_required"
        else:
            status = "available"
        yield dict(choice, item_id=entry, item_guid=str(guid), item_name=record["item_name"],
                   bag=bag, slot=slot, count=count, required_level=record["required_level"], status=status)


def _snapshot(world, player, layout, slot_field, enabled_field, level):
    catalog, play = world.client_catalog, world.play
    group = layout.groups[layout.active_group]
    enabled = player.u32(enabled_field)
    slots = []
    for index, glyph in enumerate(group.glyph_ids):
        slot_id = player.u32(slot_field + index)
        slots.append({"slot": index, "slot_id": slot_id, "type": KINDS.get(catalog.glyph_slots.get(slot_id)),
                      "unlocked": bool(enabled & (1 << index)), "glyph_id": glyph or None})
    known = []
    for spell in sorted(play.known_spells.intersection(catalog.glyph_applications)):
        choice = _choice(catalog, spell)
        glyph = choice["glyph_id"]
        choice["applied_slot"] = group.glyph_ids.index(glyph) if glyph in group.glyph_ids else None
        known.append(choice)
    return {"active_group": layout.active_group, "slots": slots, "known": known,
            "items": list(_items(world, level))}


def _learn(world, level, entry):
    item = next((row for row in _items(world, level) if row["item_id"] == entry), None)
    if item is None:
        return {"item_id": entry, "status": "not_carried_glyph"}
    if item["status"] != "available":
        return item
    if world.play.is_dead() or world.play.in_combat():
        return dict(item, status="character_unavailable")
    spell = item["spell_id"]
    before = world.play.item_count(entry)
    use = item_use.confirm(world, item["bag"], item["slot"], int(item["item_guid"]), entry, timeout=10.0)
    if use["status"] in ("rejected", "cooldown"):
        return dict(item, status=use["status"], item_use=use)
    confirmed = world.play._wait(lambda: spell in world.play.known_spells and
                                 world.play.item_count(entry) < before, 3.0)
    return dict(item, status="learned" if confirmed else "unconfirmed", item_use=use,
                known=spell in world.play.known_spells, remaining=world.play.item_count(entry))


def _apply(world, snapshot, spell, slot):
    result = {"spell_id": spell, "slot": slot, "active_group": snapshot["active_group"]}
    choice = next((row for row in snapshot["known"] if row["spell_id"] == spell), None)
    if not choice:
        return dict(result, status="not_known")
    glyph = choice["glyph_id"]
    result.update(glyph_id=glyph, type=choice["type"], name=choice["name"])
    if choice["applied_slot"] is not None:
        return dict(result, status="already_applied", applied_slot=choice["applied_slot"])
    if slot is None:
        slot = next((row["slot"] for row in snapshot["slots"] if row["unlocked"] and
                     row["type"] == choice["type"] and not row["glyph_id"]), None)
        if slot is None:
            return dict(result, status="no_free_slot")
        result["slot"] = slot
    target = snapshot["slots"][slot]
    if not target["unlocked"]:
        return dict(result, status="slot_locked")
    if not target["type"] or target["type"] != choice["type"]:
        return dict(result, status="wrong_slot_type")
    if target["glyph_id"]:
        return dict(result, status="slot_occupied", current_glyph_id=target["glyph_id"])
    result.update(talent_changes.cast(world, spell, slot, lambda group: group.glyph_ids[slot] == glyph, "applied"))
    return result


def _clear(world, layout, level, slot, confirm):
    glyph = layout.groups[layout.active_group].glyph_ids[slot]
    result = {"slot": slot, "glyph_id": glyph or None, "active_group": layout.active_group}
    if not glyph:
        return dict(result, status="already_empty")
    result.update(talent_changes.removal_cost(world, level, (89964, 90647, 111621)))
    if confirm and result["status"] == "confirmation_required":
        result.update(talent_changes.cast(world, result["spell_id"], slot,
                                          lambda group: not group.glyph_ids[slot], "cleared", result["material"]))
    return result


def _slot(value):
    slot = int(value)
    if not 0 <= slot < talents.GLYPH_SLOTS:
        raise ValueError("glyph slot must be between 0 and 5")
    return slot


def execute(world, command, args, level_field, slot_field, enabled_field):
    player = world.play.me()
    layout = world.play.talent_layout
    if player is None or layout is None or layout.active_group is None or not world.play.spellbook_seen:
        raise ValueError("wait for the character, talents and spellbook")
    level = player.u32(level_field)
    if command == "glyphs":
        if args:
            raise ValueError("usage: glyphs")
        result = _snapshot(world, player, layout, slot_field, enabled_field, level)
        emit_data(world, "glyphs", result)
        return
    if command == "glyph-apply":
        if len(args) not in (1, 2) or not 0 < int(args[0]) <= 0xFFFFFFFF:
            raise ValueError("usage: glyph-apply SPELL_ID [SLOT]")
        slot = _slot(args[1]) if len(args) > 1 else None
        state = _snapshot(world, player, layout, slot_field, enabled_field, level)
        emit_data(world, "glyph_apply_result", _apply(world, state, int(args[0]), slot))
        return
    if command == "glyph-clear":
        if not args or list(args[1:]) not in ([], ["confirm=1"]):
            raise ValueError("usage: glyph-clear SLOT [confirm=1]")
        emit_data(world, "glyph_clear_result", _clear(world, layout, level, _slot(args[0]), len(args) == 2))
        return
    if len(args) != 1 or not 0 < int(args[0]) <= 0xFFFFFFFF:
        raise ValueError("usage: glyph-learn ITEM_ID")
    emit_data(world, "glyph_learn_result", _learn(world, level, int(args[0])))
