"""Player skill fields and learned crafting recipes for build 18414."""

import struct

from wowcli.session import emit_data


COMMANDS = {"professions", "profession-recipes"}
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

        skill_id = int(args[0])
        skill = next((row for row in skills if row["skill_id"] == skill_id), None)
        if skill is None:
            raise ValueError(f"no learned profession with skill ID {skill_id}")
        recipes = world.client_catalog.profession_recipes(skill_id, world.play.known_spells)
    except (OSError, struct.error) as exc:
        raise ValueError(f"profession data unavailable: {exc}") from exc

    inventory = world.play.inventory()
    counts = {}
    for _bag, _slot, _guid, item_id, count in inventory:
        counts[item_id] = counts.get(item_id, 0) + count
    for recipe in recipes:
        for material in recipe["materials"]:
            material["in_bags"] = counts.get(material["item_id"], 0)
    emit_data(world, "profession_recipes", {"skill": skill, "recipes": recipes})
