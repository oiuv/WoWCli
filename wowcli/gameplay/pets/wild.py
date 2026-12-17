"""Discover capturable wild pets and approach one live world object."""

import math

from wowcli.gameplay.pets import battle_request, collection, collection_gaps, families, journal
from wowcli.gameplay.pets.battle import WILD_PET_FLAG
from wowcli.packet import ByteReader


def _wild(obj):
    return obj is not None and obj.kind == "unit" and obj.alive() and obj.npc_flags & WILD_PET_FLAG


def _matches(world, entry=None, guid=None, radius=math.inf):
    matches = []
    for obj in world.play.objs.values():
        if (guid is not None and obj.guid != guid) or (entry is not None and obj.entry != entry):
            continue
        if not _wild(obj):
            continue
        position = obj.position()
        if position is None:
            continue
        distance = math.dist(world.pos, position)
        if distance <= radius:
            matches.append((distance, obj, position))
    return sorted(matches, key=lambda hit: (hit[0], hit[1].guid))


def find(world, level_field, args, options):
    selection = options.get("collection")
    if (len(args) > 1 or options.keys() - {"entry", "limit", "collection"}
            or selection not in (None, "all", "missing", "owned", "room", "full", "upgrade", "blue")):
        raise ValueError("usage: pet-battle-find [RADIUS] [entry=ID] [collection=all|missing|owned|room|full|upgrade|blue] [limit=N]")
    radius = float(args[0]) if args else 100.0
    limit = int(options.get("limit", "20"))
    entry = int(options["entry"]) if "entry" in options else None
    if not math.isfinite(radius) or radius <= 0 or limit <= 0:
        raise ValueError("radius and limit must be positive")
    if entry is not None and not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("entry must be a positive creature ID")

    pets = journal.read(world, ByteReader)[0] if selection else None
    map_id = world.map_id
    hits = _matches(world, entry, radius=radius)
    rows = _describe(world, level_field, hits if selection else hits[:limit])
    if pets is not None:
        summaries = {}
        for row in rows:
            species = row["species"]
            if species not in summaries:
                summaries[species] = journal.species_summary(world.client_catalog, species, pets)
            summary = summaries[species]
            flags = world.client_catalog.battle_pet_species_flags.get(species, 0) if summary else 0
            row["collection"] = summary
            row["collection_state"] = None if summary is None else collection_gaps.state(
                summary["owned"], summary["best_quality"], not bool(flags & 0x80))
        rows = [row for row in rows if _include(selection, row["collection"], row["collection_state"])]
    matched = len(rows) if selection else len(hits)
    return {"map": map_id, "matched": matched, "pets": _names(world, rows[:limit])}


def _include(selection, summary, state):
    if selection == "all":
        return True
    if summary is None:
        return False
    if selection == "missing":
        return summary["owned"] == 0
    if selection == "owned":
        return summary["owned"] > 0
    if selection in ("upgrade", "blue"):
        return state == selection
    left = summary["remaining"]
    if left is None:
        return False
    return left == 0 if selection == "full" else left > 0


def _describe(world, level_field, hits):
    try:
        species = world.client_catalog.battle_pet_species_by_creature
    except (OSError, ValueError):
        species = {}
    rows = []
    for distance, obj, position in hits:
        species_id, family = species.get(obj.entry, (None, None))
        rows.append({"guid": str(obj.guid), "entry": obj.entry, "species": species_id, "family": family,
                     "family_name": families.name(family), "level": obj.u32(level_field) or None,
                     "position": position, "distance": round(distance, 2)})
    return rows


def _names(world, rows):
    # Resolve names only after taking the snapshot. Template requests can pump world updates.
    for row in rows:
        row["name"] = (world.quest_discovery.creature(world, row["entry"]) or {}).get("name")
    return rows


def _select(world, args, verb):
    if len(args) > 1:
        raise ValueError(f"usage: {verb} [CREATURE_ENTRY|guid=GUID]")
    guid = entry = None
    if args and args[0].startswith("guid="):
        guid = int(args[0][5:], 0)
        if not 0 < guid <= 0xFFFFFFFFFFFFFFFF:
            raise ValueError("guid must be a positive 64-bit integer")
    elif args:
        entry = int(args[0])
        if not 0 < entry <= 0xFFFFFFFF:
            raise ValueError("creature entry must be a positive ID")
    if verb == "pet-battle-start":
        battle_request.check_player(world, guid)
    if world.wild_battle.active:
        raise ValueError("a wild pet battle is already in progress")
    matches = _matches(world, entry, guid)
    if not matches:
        raise ValueError("no matching wild battle pet in sight")
    return matches[0][1]


def preview(world, reader, level_field, args):
    """Compare the currently equipped pets with a visible opponent without walking or battling."""
    target = _select(world, args, "pet-battle-preview")
    pets, slots = journal.read(world, reader)
    equipped = {slot["pet_id"]: slot["slot"] for slot in slots if slot["unlocked"] and slot["pet_id"]}
    hits = _matches(world, guid=target.guid)
    if not hits or hits[0][1] is not target:
        raise ValueError("the selected wild pet is no longer in sight")
    map_id = world.map_id
    opponent, = _names(world, _describe(world, level_field, hits))
    opponent["collection"] = journal.species_summary(world.client_catalog, opponent["species"], pets)
    try:
        kinds = world.client_catalog.battle_pet_species_families
    except (OSError, ValueError):
        kinds = {}
    lineup = []
    for pet in pets:
        slot = equipped.get(pet["pet_id"])
        if slot is None:
            continue
        family = kinds.get(pet["species"])
        try:
            choices = collection.abilities(world, pet)
        except ValueError:
            choices = None
        selected = None
        if choices is not None:
            selected = []
            for row in choices:
                if not row["selected"]:
                    continue
                damage = families.damage_matchup(world.client_catalog, row["ability_id"], row["family"],
                                                 opponent["family"])
                selected.append({"slot": row["slot"], "ability_id": row["ability_id"], "name": row["name"],
                                 "family": row["family"], "family_name": row["family_name"],
                                 "damage_vs_wild": damage})
        lineup.append({"slot": slot, "pet_id": str(pet["pet_id"]), "species": pet["species"],
                       "nickname": pet["nickname"], "level": pet["level"], "health": pet["health"],
                       "max_health": pet["max_health"], "family": family, "family_name": families.name(family),
                       "abilities": selected})
    return {"map": map_id, "wild": opponent, "lineup": sorted(lineup, key=lambda pet: pet["slot"])}


def approach(world, args):
    target = _select(world, args, "pet-battle-start")

    def goal():
        obj = world.play.objs.get(target.guid)
        if obj is target and _wild(obj):
            return obj.position()
        return None

    outcome = world.play.walk_to(goal, 8.0, "pet-battle-start", args, timeout=45, stuck_s=12,
                                 abort_fn=lambda: world.play.is_dead() or world.play.in_combat(),
                                 fail="return", stop_on_transfer=True)
    battle_request.check_player(world, target.guid)
    position = goal()
    if outcome != "ok" or position is None:
        raise ValueError("could not approach the selected wild battle pet")
    return target.guid, position
