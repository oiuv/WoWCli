"""Server-confirmed spell changes to an active talent group."""

from wowcli.gameplay import inventory


def available(world):
    play = world.play
    return not (play.is_dead() or play.in_combat() or play.vehicle or play.on_taxi() or
                play.pending_worldport is not None or world.wild_battle.active)


def removal_cost(world, level, spells):
    # SpellMgr.cpp sets the upgrade levels for the powder, dust and tome.
    spell = spells[2 if level >= 86 else 1 if level >= 81 else 0]
    if spell not in world.play.known_spells:
        return {"status": "spell_unavailable", "spell_id": spell}
    catalog = world.client_catalog
    materials = catalog.spell_materials(spell)
    if len(materials) != 1:
        return {"status": "cost_unavailable", "spell_id": spell}
    reagent = materials[0]
    entry = reagent["item_id"]
    count = world.play.item_count(entry)
    name = inventory.describe_item(world, 0, entry, count)["name"]
    return {"spell_id": spell, "material": dict(reagent, name=name, carried=count),
            "status": "missing_material" if count < reagent["required_count"] else "confirmation_required"}


def cast(world, spell, index, changed, success, material=None):
    """A spell launch alone cannot prove that the realm updated the layout."""
    play = world.play
    prior = play.talent_layout
    if not available(world):
        return {"status": "character_unavailable"}

    def observed():
        layout = play.talent_layout
        return (layout is not prior and layout is not None and layout.active_group == prior.active_group
                and changed(layout.groups[layout.active_group]))

    def settled():
        if world.casts.result and world.casts.result["status"] == "rejected":
            return True
        return observed() and (not material or play.item_count(material["item_id"]) <=
                               material["carried"] - material["required_count"])

    with world.casts.expect(spell=spell) as sequence:
        world.cast(spell, sequence=sequence, glyph_index=index)
        confirmed = play._wait(settled, 10.0)
        reply = world.casts.result
    result = {"status": "unconfirmed", "cast": reply, "cast_sequence": sequence}
    if material:
        remaining = play.item_count(material["item_id"])
        result.update(remaining=remaining, consumed=max(0, material["carried"] - remaining))
    if reply and reply["status"] == "rejected":
        result["status"] = "rejected"
    elif confirmed:
        result["status"] = success
    return result
