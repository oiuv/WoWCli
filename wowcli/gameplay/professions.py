"""Player skill fields and learned crafting recipes for build 18414."""

import struct

from wowcli.session import emit_data


COMMANDS = {"professions", "profession-recipes", "craft"}
PRIMARY = 11
SECONDARY = 9
_SKILL_WORDS = 64
_SKILL_TIER = 64
_SKILL_RANK = 128
_SKILL_CAP = 256


def skill_ranks(player, base):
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
                yield {"skill_id": skill_id, "tier": (tiers >> shift) & 0xFFFF,
                       "rank": (ranks >> shift) & 0xFFFF, "max_rank": (caps >> shift) & 0xFFFF}


def snapshot(player, base, catalog):
    skills = []
    for rank in skill_ranks(player, base):
        record = catalog.lookup("skill", rank["skill_id"])
        if record and record["category"] in (PRIMARY, SECONDARY):
            category = "primary" if record["category"] == PRIMARY else "secondary"
            skills.append(dict(rank, name=record["name"], category=category))
    return sorted(skills, key=lambda skill: skill["skill_id"])


def bag_counts(play):
    counts = {}
    for _bag, _slot, _guid, item_id, count in play.inventory():
        counts[item_id] = counts.get(item_id, 0) + count
    return counts


def craft(world, recipe, count):
    spell_id = recipe["spell_id"]
    result = {"spell_id": spell_id, "requested_count": count, "crafted_count": 0, "products": []}
    products = {item_id: 0 for item_id in recipe["product_item_ids"]}
    for _ in range(count):
        before = bag_counts(world.play)
        missing = [
            dict(material, in_bags=before.get(material["item_id"], 0))
            for material in recipe["materials"]
            if before.get(material["item_id"], 0) < material["required_count"]
        ]
        if missing:
            return dict(result, status="missing_materials", materials=missing)

        cast = world.casts.run(world, spell_id, None, 30.0)
        if cast["status"] == "rejected":
            return dict(result, status="rejected", cast=cast)
        if cast["status"] != "executed":
            return dict(result, status="unconfirmed", cast=cast)

        added = {}

        def product_arrived():
            after = bag_counts(world.play)
            added.update({item_id: max(0, after.get(item_id, 0) - before.get(item_id, 0))
                          for item_id in products})
            return any(added.values())

        if not world.play._wait(product_arrived, 5.0):
            return dict(result, status="unconfirmed", cast=cast)
        for item_id, increment in added.items():
            products[item_id] += increment
        result["crafted_count"] += 1
        result["products"] = [{"item_id": item_id, "added_count": added_count}
                              for item_id, added_count in products.items() if added_count]
    return dict(result, status="crafted")


def _craft_recipe(world, skills, args):
    if not 1 <= len(args) <= 2 or (len(args) == 2 and not args[1].startswith("count=")):
        raise ValueError("usage: craft SPELL_ID [count=N]")
    spell_id = int(args[0])
    count = int(args[1].split("=", 1)[1]) if len(args) == 2 else 1
    if count <= 0:
        raise ValueError("craft count must be positive")
    if spell_id not in world.play.known_spells:
        raise ValueError(f"recipe spell {spell_id} is not learned")
    recipe = next((recipe for skill in skills
                   for recipe in world.client_catalog.profession_recipes(skill["skill_id"], {spell_id})), None)
    if recipe is None or not recipe["product_item_ids"]:
        raise ValueError(f"spell {spell_id} has no known recipe with a fixed item product")
    emit_data(world, "craft_result", craft(world, recipe, count))


def execute(world, base, command, args):
    player = world.play.me()
    if player is None:
        raise ValueError("player state has not arrived yet")
    if command == "professions" and args:
        raise ValueError("usage: professions")
    if command == "profession-recipes" and len(args) != 1:
        raise ValueError("usage: profession-recipes SKILL_ID")
    try:
        skills = snapshot(player, base, world.client_catalog)
        if command == "professions":
            emit_data(world, "professions", {"skills": skills})
            return

        if command == "craft":
            _craft_recipe(world, skills, args)
            return

        skill_id = int(args[0])
        skill = next((row for row in skills if row["skill_id"] == skill_id), None)
        if skill is None:
            raise ValueError(f"no learned profession with skill ID {skill_id}")
        recipes = world.client_catalog.profession_recipes(skill_id, world.play.known_spells)
    except (OSError, struct.error) as exc:
        raise ValueError(f"profession data unavailable: {exc}") from exc

    counts = bag_counts(world.play)
    for recipe in recipes:
        for material in recipe["materials"]:
            material["in_bags"] = counts.get(material["item_id"], 0)
    emit_data(world, "profession_recipes", {"skill": skill, "recipes": recipes})
