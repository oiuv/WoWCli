"""Compare the account's pets with the build 18414 species catalog."""

from collections import Counter, defaultdict

from wowcli.gameplay.pets import families, journal
from wowcli.gameplay.pets.capture import quality_name
from wowcli.session import emit_data


COMMAND = "pet-collection"
USAGE = "usage: pet-collection [state=all|missing|upgrade|blue] [family=NAME] [species=ID] [limit=N] [offset=N]"
STATES = {"all", "missing", "upgrade", "blue"}


def state(owned, best_quality, battle_capable):
    if not owned:
        return "missing"
    if not battle_capable or best_quality is None:
        return "owned"
    return "blue" if best_quality >= 3 else "upgrade"


def options(args):
    result = {}
    for token in args:
        key, sep, value = token.partition("=")
        if not sep or key in result:
            raise ValueError(USAGE)
        if key == "state" and value in STATES:
            result[key] = value
        elif key == "family" and value.casefold() in families.FAMILIES:
            result[key] = families.FAMILIES.index(value.casefold())
        elif key in {"limit", "offset", "species"} and value.isdecimal():
            number = int(value)
            if not (0 <= number <= 0xFFFFFFFF if key == "offset" else
                    0 < number <= (100 if key == "limit" else 0xFFFFFFFF)):
                raise ValueError(USAGE)
            result[key] = number
        else:
            raise ValueError(USAGE)
    return result


def report(world, pets, selection):
    catalog = world.client_catalog
    try:
        species = catalog.battle_pet_collection_species
    except (OSError, ValueError) as exc:
        raise ValueError("pet-collection requires the build 18414 BattlePetSpecies.db2") from exc
    copies = defaultdict(list)
    for pet in pets:
        copies[pet["species"]].append(pet["quality"])
    rows = []
    counts = Counter()
    wanted = selection.get("state", "all")
    for key, info in sorted(species.items()):
        if selection.get("species", key) != key or selection.get("family", info["family"]) != info["family"]:
            continue
        flags = info["flags"]
        count = len(copies.get(key, ()))
        best = max(copies.get(key, ()), default=None)
        battle_capable = not bool(flags & 0x80)
        status = state(count, best, battle_capable)
        counts[status] += 1
        if wanted != "all" and wanted != status:
            continue
        capacity = journal.species_limit(flags)
        rows.append(dict(info, species=key, family_name=families.name(info["family"]), state=status,
                         battle_capable=battle_capable, owned=count, best_quality=best,
                         best_quality_name=quality_name(best) if best is not None else None,
                         remaining=max(0, capacity - count)))
    offset, limit = selection.get("offset", 0), selection.get("limit", 25)
    page = rows[offset:offset + limit]
    names = {}
    for row in page:
        entry = row["creature"]
        if entry and entry not in names:
            data = world.quest_discovery.creature(world, entry)
            names[entry] = data.get("name") if data else None
        row["name"] = names.get(entry)
    return {"scope": "client_species_catalog", "counts": {key: counts[key] for key in ("missing", "upgrade", "blue", "owned")},
            "matched": len(rows), "offset": offset, "next_offset": offset + limit if offset + limit < len(rows) else None,
            "species": page}


def execute(world, reader, args):
    selection = options(args)
    pets, _ = journal.read(world, reader)
    emit_data(world, "pet_collection", report(world, pets, selection))
