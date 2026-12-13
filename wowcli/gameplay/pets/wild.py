"""Discover capturable wild pets and approach one live world object."""

import math

from wowcli.gameplay.pets import battle_request, families
from wowcli.gameplay.pets.battle import WILD_PET_FLAG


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
    if len(args) > 1 or options.keys() - {"entry", "limit"}:
        raise ValueError("usage: pet-battle-find [RADIUS] [entry=ID] [limit=N]")
    radius = float(args[0]) if args else 100.0
    limit = int(options.get("limit", "20"))
    entry = int(options["entry"]) if "entry" in options else None
    if not math.isfinite(radius) or radius <= 0 or limit <= 0:
        raise ValueError("radius and limit must be positive")
    if entry is not None and not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("entry must be a positive creature ID")

    map_id = world.map_id
    hits = _matches(world, entry, radius=radius)
    try:
        species = world.client_catalog.battle_pet_species_by_creature
    except (OSError, ValueError):
        species = {}
    rows = []
    for distance, obj, position in hits[:limit]:
        species_id, family = species.get(obj.entry, (None, None))
        rows.append({"guid": str(obj.guid), "entry": obj.entry, "species": species_id, "family": family,
                     "family_name": families.name(family), "level": obj.u32(level_field) or None,
                     "position": position, "distance": round(distance, 2)})
    # Resolve names only after taking the snapshot. Template requests can pump world updates.
    for row in rows:
        row["name"] = (world.quest_discovery.creature(world, row["entry"]) or {}).get("name")
    return {"map": map_id, "matched": len(hits), "pets": rows}


def approach(world, args):
    if len(args) > 1:
        raise ValueError("usage: pet-battle-start [CREATURE_ENTRY|guid=GUID]")
    guid = entry = None
    if args and args[0].startswith("guid="):
        guid = int(args[0][5:], 0)
        if not 0 < guid <= 0xFFFFFFFFFFFFFFFF:
            raise ValueError("guid must be a positive 64-bit integer")
    elif args:
        entry = int(args[0])
        if not 0 < entry <= 0xFFFFFFFF:
            raise ValueError("creature entry must be a positive ID")
    battle_request.check_player(world, guid)
    if world.wild_battle.active:
        raise ValueError("a wild pet battle is already in progress")
    matches = _matches(world, entry, guid)
    if not matches:
        raise ValueError("no matching wild battle pet in sight")
    target = matches[0][1]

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
