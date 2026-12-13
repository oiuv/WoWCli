"""Filter a Battle Pet Journal snapshot before requesting creature names."""

from wowcli.gameplay.pets import families
from wowcli.gameplay.pets.capture import QUALITY, quality_name


FAVORITE = 0x01
USAGE = ("pet-lineup [species=ID] [family=NAME] [quality=NAME] [equipped=0|1] "
         "[favorite=0|1] [names=0|1] [limit=N]")


def options(args):
    selection = {}
    for arg in args:
        key, _, value = arg.partition("=")
        if key in selection or not value:
            raise ValueError("usage: " + USAGE)
        if key in {"family", "quality"}:
            labels = families.FAMILIES if key == "family" else QUALITY
            if value.lower() in labels:
                selection[key] = labels.index(value.lower())
            elif value.isdecimal() and int(value) < len(labels):
                selection[key] = int(value)
            else:
                raise ValueError(f"choose {key} from " + ", ".join(labels))
        elif key in {"equipped", "favorite", "names"} and value in {"0", "1"}:
            selection[key] = value == "1"
        elif key in {"species", "limit"} and value.isdecimal() and 0 < int(value) <= 0xFFFFFFFF:
            selection[key] = int(value)
        else:
            raise ValueError("usage: " + USAGE)
    return selection


def snapshot(world, pets, slots, selection):
    try:
        kinds = world.client_catalog.battle_pet_species_families
    except (OSError, ValueError):
        if "family" in selection:
            raise ValueError("family filtering requires BattlePetSpecies.db2") from None
        kinds = {}
    equipped = {row["pet_id"]: row["slot"] for row in slots if row["unlocked"] and row["pet_id"]}
    rows = []
    for pet in pets:
        slot = equipped.get(pet["pet_id"])
        family = kinds.get(pet["species"])
        fields = {"species": pet["species"], "family": family, "quality": pet["quality"],
                  "equipped": slot is not None, "favorite": bool(pet["flags"] & FAVORITE)}
        if any(selection[k] != v for k, v in fields.items() if k in selection):
            continue
        rows.append(dict(pet, **fields, slot=slot, pet_id=str(pet["pet_id"]),
                         family_name=families.name(family), quality_name=quality_name(pet["quality"])))

    matched = len(rows)
    if "limit" in selection:
        rows = sorted(rows, key=lambda pet: int(pet["pet_id"]))[:selection["limit"]]
    if selection.get("names"):
        names = {}
        for row in rows:
            entry = row["creature"]
            if entry not in names:
                template = world.quest_discovery.creature(world, entry) if entry else None
                names[entry] = template.get("name") if template else None
            row["name"] = names[entry]
    return {"journal_lock": world.battle_pet_journal_lock, "total": len(pets),
            "matched": matched, "pets": rows,
            "slots": [dict(slot, pet_id=str(slot["pet_id"])) for slot in slots]}
