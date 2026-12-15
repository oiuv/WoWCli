"""Inspect fishing tackle and apply a carried lure to the equipped pole."""

import struct
from typing import NamedTuple

from wowcli.gameplay import enchantments, equipment, inventory, professions
from wowcli.session import emit_data


FISHING = 356
POLE = (2, 20)
MAIN_HAND = inventory.GEAR_NAMES.index("main-hand")
USAGE = "usage: fish-tackle [lure=ITEM_GUID [preview=1] [replace=1]]"
DEFAULT_BUDGET = 25.0


class Fields(NamedTuple):
    inventory: int
    enchantment: int
    level: int
    charges: int
    skills: int
    durability: int
    max_durability: int


def _skill(player, fields):
    return professions.rank_profiles(player.me(), fields.skills).get(FISHING)


def _bonus(catalog, details):
    if details is None:
        return None
    return sum(catalog.spell_skill_base_modifiers.get((effect["spell_id"], FISHING), 0)
               for effect in details["effects"] if effect["type"] == 3 and "spell_id" in effect)


def _lure(catalog, spells, level):
    if not any(effect == 54 for spell in spells for effect, _, _ in catalog.spell_enchantments.get(spell, ())):
        return None
    try:
        recipe, slot = enchantments.spell_recipe(catalog, spells, level)
    except ValueError:
        return None
    bonus = _bonus(catalog, recipe)
    if slot != enchantments.TEMPORARY or not bonus:
        return None
    return recipe, bonus


def _type(catalog, entry):
    kind = catalog.equipment_type(entry)
    return kind[:2] if kind is not None else None


def _describe_pole(world, fields, guid, entry, count=1):
    result = inventory.describe_item(world, guid, entry, count)
    obj = world.play.objs.get(guid)
    maximum = obj.u32(fields.max_durability) if obj is not None else None
    current = obj.u32(fields.durability) if maximum else None
    return dict(result, durability=current, max_durability=maximum,
                broken=None if maximum is None else bool(maximum and current == 0))


def _temporary(world, pole, fields, level):
    if pole is None:
        return None
    observed = world.enchantments.inspect(world, pole, fields.enchantment, level)
    row = next((row for row in observed["enchantments"] if row["slot"] == "temporary"), None)
    return dict(row, fishing_bonus=_bonus(world.client_catalog, row["details"])) if row else None


def _snapshot(world, fields, level):
    player, catalog = world.play, world.client_catalog
    ranks = professions.rank_profiles(player.me(), fields.skills)
    worn_guid = inventory.equipment_slots(player, fields.inventory).get(MAIN_HAND)
    worn_obj = player.objs.get(worn_guid)
    pole = None
    if worn_obj is not None and _type(catalog, worn_obj.entry) == POLE:
        pole = equipment.owned_item(player, fields.inventory, str(worn_guid))
    pole_info = _describe_pole(world, fields, pole.guid, pole.obj.entry) if pole else None
    lure_profiles, lures, poles = {}, [], []
    for bag, slot, guid, entry, count in player.inventory():
        if not entry:
            continue
        if _type(catalog, entry) == POLE:
            poles.append(dict(_describe_pole(world, fields, guid, entry, count), bag=bag, slot=slot))
        if entry not in lure_profiles:
            use = catalog.item_use_profile(entry)
            data = _lure(catalog, use["spells"], level) if use and use["spells"] else None
            lure_profiles[entry] = (use, data)
        use, data = lure_profiles[entry]
        if data is None:
            continue
        recipe, bonus = data
        lures.append(dict(inventory.describe_item(world, guid, entry, count), bag=bag, slot=slot,
                          spell_id=recipe["spell_id"], enchantment_id=recipe["id"], fishing_bonus=bonus,
                          required_level=use["required_level"], required_skill_id=use["required_skill_id"],
                          required_skill_rank=use["required_skill_rank"],
                          status=_requirements(ranks, level, pole_info, use)))
    lures.sort(key=lambda row: (-row["fishing_bonus"], row["entry"], row["bag"], row["slot"]))
    result = {"skill": ranks.get(FISHING), "skill_id": FISHING, "carried_poles": poles, "lures": lures,
              "pole": pole_info, "active_lure": _temporary(world, pole, fields, level)}
    return result, pole


def _requirements(ranks, level, pole, use):
    if pole is None:
        return "pole_required"
    if pole["broken"]:
        return "pole_broken"
    if use["required_level"] > level:
        return "level_required"
    if skill_id := use["required_skill_id"]:
        rank = ranks.get(skill_id)
        if rank is None:
            return "skill_unconfirmed"
        if rank["effective_rank"] < max(1, use["required_skill_rank"]):
            return "skill_too_low"
    return "ready"


def _run(world, writer, fields, lure_guid, preview, replace):
    player, guid, map_id = world.play, world.char_guid, world.map_id
    me = player.me()
    result = {"preview": preview, "request_sent": False}
    if me is None or player.pending_worldport is not None:
        return dict(result, status="unavailable")
    level = me.u32(fields.level)
    state, pole = _snapshot(world, fields, level)
    result.update(state)
    if lure_guid is None:
        return dict(result, status="observed")
    if pole is None:
        return dict(result, status="pole_required")
    if state["pole"]["broken"]:
        return dict(result, status="pole_broken")
    if player.is_dead():
        return dict(result, status="unavailable")
    if not any(row[2] == lure_guid and row[3] for row in player.inventory()):
        return dict(result, status="lure_not_carried")

    def same_session():
        return (world.play is player and world.char_guid == guid and world.map_id == map_id
                and player.pending_worldport is None and player.me() is not None)

    source, spells = world.enchantments.read_scroll(world, writer, fields.inventory, str(lure_guid))
    if not same_session():
        return dict(result, status="session_changed")
    if inventory.equipment_slots(player, fields.inventory).get(MAIN_HAND) != pole.guid:
        return dict(result, status="pole_changed")
    template = world.item_templates.records[source.obj.entry]
    data = _lure(world.client_catalog, spells, level)
    if data is None:
        return dict(result, status="not_a_fishing_lure")
    recipe, bonus = data
    use = {"required_level": template.required_level, "required_skill_id": template.required_skill,
           "required_skill_rank": template.required_skill_rank}
    ranks = professions.rank_profiles(player.me(), fields.skills)
    before = ranks.get(FISHING)
    pole_info = _describe_pole(world, fields, pole.guid, pole.obj.entry)
    current = _temporary(world, pole, fields, level)
    result.update(selected_lure={**inventory.describe_item(world, source.guid, source.obj.entry, source.count),
                                 **use, "spell_id": recipe["spell_id"], "enchantment_id": recipe["id"],
                                 "fishing_bonus": bonus},
                  active_lure=current, skill=before, pole=pole_info)
    ready = _requirements(ranks, level, pole_info, use)
    if ready != "ready":
        return dict(result, status=ready)
    if current and not replace:
        status = "already_applied" if current["enchantment_id"] == recipe["id"] else "replace_required"
        return dict(result, status=status)
    cooldown = player.combat.blocking_cooldown(guid, item_id=source.obj.entry)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    old_bonus = current["fishing_bonus"] if current else 0
    expected = before["effective_rank"] + bonus - old_bonus if before is not None and old_bonus is not None else None
    result["expected_effective_rank"] = expected
    if preview:
        return dict(result, status="ready")

    source = equipment.owned_item(player, fields.inventory, str(lure_guid))
    if source.bag == inventory.BACKPACK and source.slot < len(inventory.GEAR_NAMES):
        return dict(result, status="lure_not_carried")
    application = world.enchantments.apply(world, pole, source, recipe, enchantments.TEMPORARY,
                                           fields.enchantment, replace, fields.charges)
    result.update(application=application, request_sent=application["status"] not in {"already_applied", "cooldown"})
    if not same_session():
        return dict(result, status="session_changed")
    if application["status"] != "applied":
        return dict(result, status=application["status"])

    def observed_skill():
        current_rank = _skill(player, fields)
        return current_rank is not None and current_rank["effective_rank"] == expected

    if expected is not None:
        player._wait(lambda: not same_session() or observed_skill(), 2.0)
    if not same_session():
        return dict(result, status="session_changed")
    if inventory.equipment_slots(player, fields.inventory).get(MAIN_HAND) != pole.guid:
        return dict(result, status="pole_changed")
    after = _skill(player, fields)
    return dict(result, status="applied", skill_after=after, active_lure=_temporary(world, pole, fields, level),
                skill_bonus_confirmed=observed_skill() if expected is not None else None)


def execute(world, writer, fields, args, positional, options):
    value = options.get("lure")
    if (positional or len(args) != len(options) or options.keys() - {"lure", "preview", "replace"}
            or value is None and options or options.get("preview", "1") != "1" or options.get("replace", "1") != "1"
            or value is not None and (not value.isdecimal() or not 0 < int(value) < 1 << 64)):
        raise ValueError(USAGE)
    try:
        result = _run(world, writer, fields, int(value) if value else None, "preview" in options, "replace" in options)
    except (FileNotFoundError, struct.error) as exc:
        result = {"status": "data_unavailable", "reason": str(exc)}
    emit_data(world, "fish_tackle", result)
