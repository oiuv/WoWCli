"""Learn a battle pet from a teaching item in the carried inventory."""

from wowcli.gameplay.pets import journal
from wowcli.session import emit_data


LEARN_ITEM = 0x1540
COMMANDS = {"pet-learn-items", "pet-learn"}
UNIQUE_SPECIES = 0x40


def _items(world, stack_field):
    try:
        teaching_items = world.client_catalog.battle_pet_teaching_items
    except (OSError, ValueError) as exc:
        raise ValueError("could not read the 18414 battle pet teaching item tables") from exc

    for bag, slot, guid, entry, _ in world.play.inventory():
        record = teaching_items.get(entry)
        if record is not None:
            item = world.play.objs.get(guid)
            count = item.u32(stack_field, None) if item is not None else None
            yield dict(record, item_guid=str(guid), entry=entry, bag=bag, slot=slot, count=count)


def _learn(world, reader, pack, stack_field, level_field, guid):
    before, _ = journal.read(world, reader)
    item = next((item for item in _items(world, stack_field) if item["item_guid"] == str(guid)), None)
    if item is None:
        raise ValueError("select a carried teaching item from pet-learn-items")

    species = item["species"]
    limit = 1 if item["species_flags"] & UNIQUE_SPECIES else 3
    owned = sum(pet["species"] == species for pet in before)
    result = {"item": item, "owned_before": owned, "species_limit": limit, "consumed": False}
    if owned >= limit:
        return dict(result, status="species_limit")
    if item["count"] is None or item["count"] < 1:
        return dict(result, status="unconfirmed_stack")
    if item["count"] > 1:
        return dict(result, status="split_required")

    player = world.play.me()
    if player is None or player.u32(level_field) < item["required_level"]:
        return dict(result, status="level_required")

    world.send_packet(LEARN_ITEM, pack(guid, (7, 1, 0, 5, 4, 2, 3, 6), (2, 3, 4, 1, 5, 7, 0, 6)))
    after, _ = journal.read(world, reader)
    known = {pet["pet_id"] for pet in before}
    new_pets = [{"pet_id": str(pet["pet_id"]), "species": pet["species"]}
                for pet in after if pet["pet_id"] not in known]

    def consumed():
        return all(row[2] != guid for row in world.play.inventory())

    if new_pets:
        world.play._wait(consumed, 3.0)
    result.update(consumed=consumed(), new_pets=new_pets)
    if result["consumed"] and len(new_pets) == 1 and new_pets[0]["species"] == species:
        return dict(result, status="learned", pet_id=new_pets[0]["pet_id"])
    return dict(result, status="unconfirmed")


def execute(world, reader, pack, stack_field, level_field, verb, args):
    if verb == "pet-learn-items":
        if args:
            raise ValueError("usage: pet-learn-items")
        emit_data(world, "pet_learn_items", {"items": list(_items(world, stack_field))})
        return
    if len(args) != 1 or not 0 < int(args[0], 0) <= 0xFFFFFFFFFFFFFFFF:
        raise ValueError("usage: pet-learn ITEM_GUID")
    if world.play.is_dead():
        raise ValueError("the player must be alive")
    if world.wild_battle.active:
        raise ValueError("finish the active pet battle first")
    emit_data(world, "pet_learn_result", _learn(world, reader, pack, stack_field, level_field, int(args[0], 0)))
