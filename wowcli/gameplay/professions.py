"""Player skill fields and learned crafting recipes for build 18414."""

import struct

from wowcli import profession_data
from wowcli.gameplay import spell_focus, spell_supplies
from wowcli.gameplay.inventory import carried_counts
from wowcli.session import emit_data


COMMANDS = {"professions", "profession-unlearn", "profession-recipes", "profession-specializations",
            "profession-spec-unlearn", "craft"}
PRIMARY = 11
SECONDARY = 9
# SkillLine category 9 also contains riding and racial traits.
SECONDARY_SKILLS = {129, 185, 356, 794, *range(975, 981)}
UNLEARN_SKILL = 0x0268
UNLEARN_SPECIALIZATION = 0x1841
SPELL_FAILED_NOT_READY = 70
_SKILL_WORDS = 64
_SKILL_TIER = 64
_SKILL_RANK = 128
_SKILL_CAP = 256
_SKILL_MODIFIER = 320
_SKILL_TALENT = 384


def skill_ranks(player, base, *, effective=False):
    """Optionally include the two bonuses used by Player::GetSkillValue."""
    for word in range(_SKILL_WORDS):
        field = base + word
        ids = player.u32(field)
        if not ids:
            continue
        tiers = player.u32(field + _SKILL_TIER)
        ranks = player.u32(field + _SKILL_RANK)
        caps = player.u32(field + _SKILL_CAP)
        for shift in (0, 16):
            skill_id = (ids >> shift) & 0xFFFF
            if skill_id:
                rank = (ranks >> shift) & 0xFFFF
                if effective:
                    rank += (player.u32(field + _SKILL_MODIFIER) >> shift) & 0xFFFF
                    rank += (player.u32(field + _SKILL_TALENT) >> shift) & 0xFFFF
                    rank &= 0xFFFF
                yield {"skill_id": skill_id, "tier": (tiers >> shift) & 0xFFFF,
                       "rank": rank, "max_rank": (caps >> shift) & 0xFFFF}


def rank_profiles(player, field):
    if player is None:
        return {}
    effective = {row["skill_id"]: row["rank"]
                 for row in skill_ranks(player, field, effective=True)}
    return {row["skill_id"]: {"rank": row["rank"], "max_rank": row["max_rank"],
                             "effective_rank": effective.get(row["skill_id"])}
            for row in skill_ranks(player, field)}


def snapshot(player, base, catalog):
    skills = []
    for rank in skill_ranks(player, base):
        record = catalog.lookup("skill", rank["skill_id"])
        if record and (record["category"] == PRIMARY
                       or record["category"] == SECONDARY and rank["skill_id"] in SECONDARY_SKILLS):
            category = "primary" if record["category"] == PRIMARY else "secondary"
            skills.append(dict(rank, name=record["name"], category=category))
    return sorted(skills, key=lambda skill: skill["skill_id"])


def specializations(world, skills):
    catalog = world.client_catalog
    known = world.play.known_spells
    rows = []
    for skill in skills:
        options = []
        for spell_id in profession_data.SPECIALIZATIONS.get(skill["skill_id"], ()):
            spell = catalog.lookup("spell", spell_id)
            options.append({"spell_id": spell_id, "name": spell["name"] if spell else None,
                            "active": spell_id in known})
            if spell_id in known and spell_id in profession_data.UNLEARN_SPECIALIZATIONS:
                options[-1]["unlearn_preview"] = f"profession-spec-unlearn {spell_id}"
        if options:
            rows.append({"skill": skill, "specializations": options})
    return {"spellbook_received": world.play.spellbook_seen, "professions": rows}


def unlearn(world, base, skill, confirm):
    if skill["category"] != "primary":
        raise ValueError("only primary professions can be unlearned")
    if not world.play.spellbook_seen:
        raise ValueError("wait for the spellbook")
    skill_id = skill["skill_id"]
    known = world.play.known_spells
    recipes = world.client_catalog.profession_recipes(skill_id, known)
    recipe_ids = sorted(row["spell_id"] for row in recipes)
    specialties = sorted(known.intersection(profession_data.SPECIALIZATIONS.get(skill_id, ())))
    result = {"skill": skill, "recipe_count": len(recipe_ids), "active_specialization_ids": specialties,
              "warning": "Unlearning a primary profession removes its ranks and learned recipes."}
    if not confirm:
        return dict(result, status="preview", command=f"profession-unlearn {skill_id} confirm=1")

    def removed():
        player = world.play.me()
        return player is not None and all(row["skill_id"] != skill_id for row in skill_ranks(player, base))

    world.send_packet(UNLEARN_SKILL, struct.pack("<I", skill_id))
    confirmed = world.play._wait(removed, 5.0)
    return dict(result, status="unlearned" if confirmed else "unconfirmed",
                observed_removed_recipes=sum(s not in world.play.known_spells for s in recipe_ids))


def unlearn_specialty(world, skills, spell_id, confirm):
    if spell_id not in profession_data.UNLEARN_SPECIALIZATIONS:
        raise ValueError("choose a supported spell ID from profession-specializations")
    if not world.play.spellbook_seen:
        raise ValueError("wait for the spellbook")
    index, skill_id, quest = profession_data.UNLEARN_SPECIALIZATIONS[spell_id]
    skill = next((row for row in skills if row["skill_id"] == skill_id), None)
    known = world.play.known_spells
    if not skill or spell_id not in known:
        raise ValueError("the selected profession specialization is not active")

    def describe(sid):
        spell = world.client_catalog.lookup("spell", sid)
        return {"spell_id": sid, "name": spell["name"] if spell else None}

    recipes = known.intersection(profession_data.SPECIALTY_RECIPES.get(spell_id, ()))
    result = {"skill": skill, "specialization": describe(spell_id), "reset_quest_id": quest,
              "affected_recipes": [describe(sid) for sid in sorted(recipes)]}
    if not confirm:
        return dict(result, status="preview", command=f"profession-spec-unlearn {spell_id} confirm=1")

    def removed():
        return (world.play.spellbook_seen and spell_id not in world.play.known_spells
                and recipes.isdisjoint(world.play.known_spells))

    world.send_packet(UNLEARN_SPECIALIZATION, bytes([index]))
    confirmed = world.play._wait(removed, 5.0)
    return dict(result, status="unlearned" if confirmed else "unconfirmed",
                specialty_removed=spell_id not in world.play.known_spells,
                observed_removed_recipe_ids=sorted(recipes.difference(world.play.known_spells)))


def _cooldown(world, spell_id):
    return world.play.combat.blocking_cooldown(world.char_guid, spell_id=spell_id)


def craft(world, recipe, count):
    spell_id = recipe["spell_id"]
    play = world.play
    result = {"spell_id": spell_id, "requested_count": count, "crafted_count": 0,
              "products": [], "learned_spell_ids": []}
    totals = {}
    learned = set()
    fixed_products = recipe["product_item_ids"]
    variable_product = recipe.get("variable_product", False)
    may_discover = recipe.get("may_discover", False)
    for _ in range(count):
        cooldown = _cooldown(world, spell_id)
        if cooldown is not None:
            return dict(result, status="cooldown", cooldown=cooldown)
        before = carried_counts(play)
        missing = [
            dict(material, in_bags=before[material["item_id"]])
            for material in recipe["materials"]
            if before[material["item_id"]] < material["required_count"]
        ]
        if missing:
            return dict(result, status="missing_materials", materials=missing)

        spells_before = set(play.known_spells)
        cast = world.casts.run(world, spell_id, None, 30.0)
        if cast["status"] == "rejected":
            if cast["reason"] == SPELL_FAILED_NOT_READY:
                return dict(result, status="cooldown", cooldown=_cooldown(world, spell_id), cast=cast)
            return dict(result, status="rejected", cast=cast)
        if cast["status"] != "executed":
            return dict(result, status="unconfirmed", cast=cast)

        additions = {}

        def observed():
            after = carried_counts(play)
            candidates = after if variable_product else fixed_products
            additions.clear()
            additions.update({item: after[item] - before[item] for item in candidates if after[item] > before[item]})
            return bool(additions or (not fixed_products and may_discover and play.known_spells - spells_before))

        if not play._wait(observed, 5.0):
            return dict(result, status="unconfirmed", cast=cast)
        if may_discover and play.known_spells == spells_before:
            play._wait(lambda: bool(play.known_spells - spells_before), 0.4)
        if not observed():
            return dict(result, status="unconfirmed", cast=cast)
        learned.update(play.known_spells - spells_before)
        for item_id, increment in additions.items():
            totals[item_id] = totals.get(item_id, 0) + increment
        result["crafted_count"] += 1
        result["products"] = [{"item_id": item_id, "added_count": increment}
                              for item_id, increment in sorted(totals.items())]
        result["learned_spell_ids"] = sorted(learned)
    return dict(result, status="crafted")


def _craft_args(args):
    usage = "usage: craft SPELL_ID [count=N] [preview=1]"
    if not args or not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF:
        raise ValueError(usage)
    count, preview = None, False
    for token in args[1:]:
        if token == "preview=1" and not preview:
            preview = True
        elif token.startswith("count=") and count is None and token[6:].isdecimal():
            count = int(token[6:])
            if count <= 0:
                raise ValueError("craft count must be positive")
        else:
            raise ValueError(usage)
    return int(args[0]), count or 1, preview


def _craft_preview(world, recipe, count):
    spell = recipe["spell_id"]
    focus = spell_focus.locate(world, spell)
    # The focus query can receive inventory updates. Count materials afterwards.
    supplies = spell_supplies.requirements(world, spell, count=count, materials=recipe["materials"])
    materials = supplies["materials"]
    maximum = min((row["in_bags"] // row["required_count"] for row in materials), default=None)
    return {"status": "preview", "spell_id": spell, "name": recipe["name"], "requested_count": count,
            "crafted_count": 0, "materials": materials, "max_by_materials": maximum,
            "materials_sufficient": maximum is None or maximum >= count, "spell_focus": focus,
            "tools": supplies["tools"], "tool_categories": supplies["tool_categories"],
            "supplies_status": supplies["status"],
            "cooldown": _cooldown(world, spell), "product_item_ids": recipe["product_item_ids"],
            "variable_product": recipe["variable_product"], "may_discover": recipe["may_discover"]}


def _craft_recipe(world, skills, args):
    spell_id, count, preview = _craft_args(args)
    if spell_id not in world.play.known_spells:
        raise ValueError(f"recipe spell {spell_id} is not learned")
    recipe = next((recipe for skill in skills
                   for recipe in world.client_catalog.profession_recipes(skill["skill_id"], {spell_id})), None)
    if recipe is None or not (recipe["product_item_ids"] or recipe["variable_product"] or recipe["may_discover"]):
        raise ValueError(f"spell {spell_id} has no supported item-creation or research effect")
    if preview:
        emit_data(world, "craft_result", _craft_preview(world, recipe, count))
        return
    result = craft(world, recipe, count)
    learned_recipes = world.client_catalog.profession_recipes(recipe["skill_id"], set(result["learned_spell_ids"]))
    result["discovered_recipes"] = [{"spell_id": row["spell_id"], "name": row["name"]} for row in learned_recipes]
    emit_data(world, "craft_result", result)


def execute(world, base, command, args):
    player = world.play.me()
    if player is None:
        raise ValueError("player state has not arrived yet")
    if command == "professions" and args:
        raise ValueError("usage: professions")
    if command in ("profession-unlearn", "profession-spec-unlearn"):
        if not args or list(args[1:]) not in ([], ["confirm=1"]):
            key = "SPELL_ID" if command == "profession-spec-unlearn" else "SKILL_ID"
            raise ValueError(f"usage: {command} {key} [confirm=1]")
    if command == "profession-recipes" and (not 1 <= len(args) <= 2
                                            or len(args) == 2 and not args[1].startswith("spell=")):
        raise ValueError("usage: profession-recipes SKILL_ID [spell=ID]")
    if command == "profession-specializations" and len(args) > 1:
        raise ValueError("usage: profession-specializations [SKILL_ID]")
    try:
        skills = snapshot(player, base, world.client_catalog)
        if command == "professions":
            emit_data(world, "professions", {"skills": skills})
            return

        if command == "craft":
            _craft_recipe(world, skills, args)
            return

        if command == "profession-specializations" and not args:
            emit_data(world, "profession_specializations", specializations(world, skills))
            return

        if command == "profession-spec-unlearn":
            result = unlearn_specialty(world, skills, int(args[0]), len(args) == 2)
            emit_data(world, "profession_spec_unlearn", result)
            return

        skill_id = int(args[0])
        skill = next((row for row in skills if row["skill_id"] == skill_id), None)
        if skill is None:
            raise ValueError(f"no learned profession with skill ID {skill_id}")
        if command == "profession-unlearn":
            emit_data(world, "profession_unlearn", unlearn(world, base, skill, len(args) == 2))
            return
        if command == "profession-specializations":
            emit_data(world, "profession_specializations", specializations(world, [skill]))
            return
        known = world.play.known_spells
        if len(args) == 2:
            known = known & {int(args[1][6:])}
        recipes = world.client_catalog.profession_recipes(skill_id, known)
    except (OSError, struct.error) as exc:
        raise ValueError(f"profession data unavailable: {exc}") from exc

    counts = carried_counts(world.play)
    cooldowns = {row["spell_id"]: row for row in world.play.combat.cooldown_snapshot(world.char_guid)["observed"]}
    for recipe in recipes:
        recipe["cooldown"] = cooldowns.get(recipe["spell_id"])
        for material in recipe["materials"]:
            material["in_bags"] = counts[material["item_id"]]
    emit_data(world, "profession_recipes", {"skill": skill, "recipes": recipes})
